"""Sliding-window rate limiter shared by every API worker and instance.

Public, abuse-prone actions (sign-in, verification resends, the Contact form,
CV uploads, ...) are guarded by :class:`SlidingWindowLimiter`. A named limiter
keeps its state in Redis, so the count is the same in every uvicorn worker and
every API container and survives a restart: a client cannot multiply its
budget by landing on another worker.

Redis is reached with short timeouts. When it does not answer, the limiter
falls back to an in-process window for ``REDIS_RETRY_SECONDS`` and then tries
Redis again, so an outage degrades the guard to per-worker counting instead of
failing every request (a limit is still enforced; it never fails open).

``RATE_LIMIT_BACKEND=memory`` keeps everything in process (the test suite,
single-process local runs). A limiter created without a ``name`` is always
in-process too, since an anonymous one has no stable Redis key.

Keys are stored as ``ratelimit:{<name>:<key>}``; callers pass keys that do not
identify a person in clear text (an IP address, or :func:`hashed_key` of an
email).
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import weakref
from collections import deque
from typing import Any

import redis

from app.core.config import settings

logger = logging.getLogger(__name__)

#: After a Redis error, use the in-process window this long before retrying.
REDIS_RETRY_SECONDS = 30.0
_REDIS_TIMEOUT_SECONDS = 0.5

# Atomic sliding window on a sorted set. Scores are Redis server time in ms, so
# every instance shares one clock. Returns {allowed, retry_after_ms}.
#   ARGV[1] window in ms, ARGV[2] limit, ARGV[3] mode:
#     "check"  record the event when under the limit (allowed=0 when over)
#     "peek"   only report whether the key is at the limit
#     "hit"    record unconditionally (counts failures, e.g. wrong passwords)
_SCRIPT = """
local key = KEYS[1]
local seq_key = KEYS[2]
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local mode = ARGV[3]
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
local full = count >= limit
if mode == 'hit' or (mode == 'check' and not full) then
  local seq = redis.call('INCR', seq_key)
  redis.call('PEXPIRE', seq_key, window)
  redis.call('ZADD', key, now, tostring(now) .. '-' .. tostring(seq))
  redis.call('PEXPIRE', key, window)
  count = count + 1
end
if mode == 'hit' then
  full = count >= limit
end
if full then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] then
    retry = tonumber(oldest[2]) + window - now
  end
  return {0, retry}
end
return {1, 0}
"""

_redis_lock = threading.Lock()
_redis_client: redis.Redis | None = None
_redis_script: Any = None
_redis_down_until = 0.0

# Every limiter created, so the test suite can clear them all at once.
_registry: weakref.WeakSet[SlidingWindowLimiter] = weakref.WeakSet()


def hashed_key(value: str) -> str:
    """A stable, non-reversible limiter key for personal data such as an email."""
    normalized = value.strip().lower().encode("utf-8")
    return hashlib.sha256(normalized).hexdigest()[:32]


def _get_redis() -> tuple[redis.Redis, Any] | None:
    """The shared client and script, or ``None`` while Redis is marked down."""
    global _redis_client, _redis_script
    if time.monotonic() < _redis_down_until:
        return None
    with _redis_lock:
        if _redis_client is None:
            _redis_client = redis.from_url(
                settings.REDIS_URL,
                socket_timeout=_REDIS_TIMEOUT_SECONDS,
                socket_connect_timeout=_REDIS_TIMEOUT_SECONDS,
                health_check_interval=30,
            )
            _redis_script = _redis_client.register_script(_SCRIPT)
        return _redis_client, _redis_script


def _mark_redis_down(exc: Exception) -> None:
    global _redis_down_until
    if time.monotonic() >= _redis_down_until:
        logger.warning(
            "Rate limiter: Redis unavailable (%s); using per-worker limits for %.0fs",
            type(exc).__name__,
            REDIS_RETRY_SECONDS,
        )
    _redis_down_until = time.monotonic() + REDIS_RETRY_SECONDS


class _MemoryWindow:
    """In-process sliding window (one per limiter; also the Redis fallback)."""

    def __init__(self, max_events: int, window_seconds: float) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def _prune(self, key: str, now: float) -> deque[float]:
        cutoff = now - self.window_seconds
        # Drop idle keys so the map cannot grow without bound.
        for stale in [k for k, s in self._events.items() if not s or s[-1] < cutoff]:
            del self._events[stale]
        stamps = self._events.setdefault(key, deque())
        while stamps and stamps[0] < cutoff:
            stamps.popleft()
        return stamps

    def run(self, key: str, mode: str) -> tuple[bool, float]:
        now = time.monotonic()
        with self._lock:
            stamps = self._prune(key, now)
            full = len(stamps) >= self.max_events
            if mode == "hit" or (mode == "check" and not full):
                stamps.append(now)
            if mode == "hit":
                full = len(stamps) >= self.max_events
            if full:
                return False, max(0.0, stamps[0] + self.window_seconds - now)
            return True, 0.0

    def clear(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


class SlidingWindowLimiter:
    """Allow at most ``max_events`` per ``window_seconds`` for each key.

    ``name`` (unique per limiter) turns on the shared Redis store; without it
    the limiter only counts within this process.
    """

    def __init__(self, max_events: int, window_seconds: float, *, name: str | None = None) -> None:
        if max_events < 1 or window_seconds <= 0:
            raise ValueError("max_events must be >= 1 and window_seconds > 0")
        self.max_events = max_events
        self.window_seconds = window_seconds
        self.name = name
        self._memory = _MemoryWindow(max_events, window_seconds)
        self._retry_lock = threading.Lock()
        self._last_retry: dict[str, float] = {}
        _registry.add(self)

    # -- backend -------------------------------------------------------------

    def _uses_redis(self) -> bool:
        return self.name is not None and settings.RATE_LIMIT_BACKEND == "redis"

    def _redis_keys(self, key: str) -> list[str]:
        # The hash tag keeps both keys in one slot on a Redis Cluster.
        base = f"ratelimit:{{{self.name}:{key}}}"
        return [base, f"{base}:seq"]

    def _run(self, key: str, mode: str) -> tuple[bool, float]:
        if self._uses_redis():
            backend = _get_redis()
            if backend is not None:
                try:
                    allowed, retry_ms = backend[1](
                        keys=self._redis_keys(key),
                        args=[int(self.window_seconds * 1000), self.max_events, mode],
                    )
                    return bool(int(allowed)), max(0.0, float(retry_ms) / 1000.0)
                except redis.RedisError as exc:
                    _mark_redis_down(exc)
        return self._memory.run(key, mode)

    def _remember(self, key: str, result: tuple[bool, float]) -> bool:
        allowed, retry = result
        with self._retry_lock:
            if allowed:
                self._last_retry.pop(key, None)
            else:
                if len(self._last_retry) > 10_000:
                    self._last_retry.clear()
                self._last_retry[key] = retry
        return allowed

    # -- public API ----------------------------------------------------------

    def check(self, key: str) -> bool:
        """Record an event for ``key``; return ``False`` when over the limit."""
        return self._remember(key, self._run(key, "check"))

    def is_limited(self, key: str) -> bool:
        """Whether ``key`` is at the limit, without recording anything."""
        return not self._remember(key, self._run(key, "peek"))

    def hit(self, key: str) -> bool:
        """Record an event even at the limit; ``False`` once the limit is reached."""
        return self._remember(key, self._run(key, "hit"))

    def retry_after(self, key: str) -> float:
        """Seconds until ``key`` may act again, after a refused call (else 0)."""
        with self._retry_lock:
            return self._last_retry.get(key, 0.0)

    def clear(self, key: str) -> None:
        """Forget ``key``'s events (e.g. after a successful sign-in)."""
        with self._retry_lock:
            self._last_retry.pop(key, None)
        self._memory.clear(key)
        if self._uses_redis():
            backend = _get_redis()
            if backend is not None:
                try:
                    backend[0].delete(*self._redis_keys(key))
                except redis.RedisError as exc:
                    _mark_redis_down(exc)

    def reset(self) -> None:
        """Forget every recorded event (used by the test suite)."""
        with self._retry_lock:
            self._last_retry.clear()
        self._memory.reset()
        if self._uses_redis():
            backend = _get_redis()
            if backend is not None:
                try:
                    client = backend[0]
                    keys = list(client.scan_iter(match=f"ratelimit:{{{self.name}:*", count=500))
                    if keys:
                        client.delete(*keys)
                except redis.RedisError as exc:
                    _mark_redis_down(exc)


def reset_all_limiters() -> None:
    """Clear every limiter in this process (test isolation)."""
    for limiter in list(_registry):
        limiter.reset()
