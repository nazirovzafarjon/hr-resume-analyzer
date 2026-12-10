"""SlidingWindowLimiter: in-process windows, the shared Redis store, fallback."""

from __future__ import annotations

import logging
import uuid

import pytest
import redis

from app.core import rate_limit
from app.core.config import settings
from app.core.rate_limit import SlidingWindowLimiter, hashed_key


class TestMemoryWindow:
    def test_check_allows_up_to_the_limit(self):
        limiter = SlidingWindowLimiter(3, 60)
        assert [limiter.check("a") for _ in range(4)] == [True, True, True, False]
        assert 0 < limiter.retry_after("a") <= 60
        assert limiter.check("b")  # keys are independent

    def test_hit_records_even_at_the_limit(self):
        limiter = SlidingWindowLimiter(2, 60)
        assert limiter.hit("k") is True
        assert limiter.hit("k") is False  # the second failure reaches the limit
        assert limiter.is_limited("k")

    def test_is_limited_does_not_record(self):
        limiter = SlidingWindowLimiter(1, 60)
        for _ in range(5):
            assert not limiter.is_limited("k")
        assert limiter.check("k")
        assert limiter.is_limited("k")

    def test_clear_and_reset(self):
        limiter = SlidingWindowLimiter(1, 60)
        limiter.check("k")
        limiter.clear("k")
        assert limiter.check("k")
        limiter.reset()
        assert limiter.check("k")

    def test_window_expires(self, monkeypatch):
        clock = [1000.0]
        monkeypatch.setattr(rate_limit.time, "monotonic", lambda: clock[0])
        limiter = SlidingWindowLimiter(1, 10)
        assert limiter.check("k")
        assert not limiter.check("k")
        clock[0] += 10.5
        assert limiter.check("k")

    def test_rejects_bad_limits(self):
        with pytest.raises(ValueError):
            SlidingWindowLimiter(0, 60)
        with pytest.raises(ValueError):
            SlidingWindowLimiter(1, 0)

    def test_hashed_key_normalizes_and_hides(self):
        assert hashed_key(" A@Example.com ") == hashed_key("a@example.com")
        assert "@" not in hashed_key("a@example.com")


def _redis_available() -> bool:
    try:
        return bool(redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5).ping())
    except redis.RedisError:
        return False


@pytest.fixture
def redis_backend(monkeypatch):
    if not _redis_available():
        pytest.skip("Redis is not reachable")
    monkeypatch.setattr(settings, "RATE_LIMIT_BACKEND", "redis")
    monkeypatch.setattr(rate_limit, "_redis_down_until", 0.0)
    return redis.from_url(settings.REDIS_URL)


def _named(max_events: int, window: float) -> SlidingWindowLimiter:
    # A unique name per test: parallel suites on one Redis never collide.
    return SlidingWindowLimiter(max_events, window, name=f"test-{uuid.uuid4().hex}")


class TestRedisBackend:
    def test_shared_between_limiter_instances(self, redis_backend):
        """Two workers = two objects with one name: they share one count."""
        first = _named(2, 60)
        second = SlidingWindowLimiter(2, 60, name=first.name)
        try:
            assert first.check("ip")
            assert second.check("ip")
            assert not first.check("ip")
            assert not second.check("ip")
            assert 0 < second.retry_after("ip") <= 60
        finally:
            first.reset()

    def test_hit_peek_clear(self, redis_backend):
        limiter = _named(2, 60)
        try:
            assert limiter.hit("k")
            assert not limiter.is_limited("k")
            assert not limiter.hit("k")
            assert limiter.is_limited("k")
            limiter.clear("k")
            assert not limiter.is_limited("k")
        finally:
            limiter.reset()

    def test_keys_expire_with_the_window(self, redis_backend):
        limiter = _named(1, 30)
        try:
            limiter.check("k")
            key = f"ratelimit:{{{limiter.name}:k}}"
            assert 0 < redis_backend.pttl(key) <= 30_000
        finally:
            limiter.reset()

    def test_reset_removes_only_its_own_keys(self, redis_backend):
        mine, other = _named(1, 60), _named(1, 60)
        try:
            mine.check("k")
            other.check("k")
            mine.reset()
            assert mine.check("k")
            assert not other.check("k")
        finally:
            mine.reset()
            other.reset()


class TestRedisOutage:
    def test_falls_back_to_memory_and_still_limits(self, monkeypatch, caplog):
        monkeypatch.setattr(settings, "RATE_LIMIT_BACKEND", "redis")
        dead = redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.2, socket_timeout=0.2)
        monkeypatch.setattr(rate_limit, "_redis_client", dead)
        monkeypatch.setattr(rate_limit, "_redis_script", dead.register_script(rate_limit._SCRIPT))
        monkeypatch.setattr(rate_limit, "_redis_down_until", 0.0)

        limiter = SlidingWindowLimiter(1, 60, name="outage-test")
        with caplog.at_level(logging.WARNING, logger="app.core.rate_limit"):
            assert limiter.check("k")
            assert not limiter.check("k")  # never fails open
        assert "Redis unavailable" in caplog.text
        # Marked down: the next calls skip Redis instead of waiting on timeouts.
        assert rate_limit._get_redis() is None
