"""Brute-force guard for password sign-in (OWASP ASVS 2.2.1).

Two sliding windows count *failed* password attempts (app.core.rate_limit,
shared through Redis by every worker and instance):

* per account: ``LOGIN_MAX_FAILURES_PER_ACCOUNT`` wrong passwords for one email
  within ``LOGIN_FAILURE_WINDOW_SECONDS`` lock that email. It is applied to
  unknown emails exactly like real ones, so the 429 never reveals whether an
  account exists. The email is stored only as a hash.
* per IP: ``LOGIN_MAX_FAILURES_PER_IP`` wrong passwords from one address across
  any emails lock that address (credential stuffing / password spraying).

A locked request is refused before the password is checked, so it also costs
no bcrypt work. A successful sign-in clears the account window (not the IP
one: an attacker who owns one account must not reset the spraying counter).
The lock is temporary by design: a permanent lockout would let anyone lock a
victim out of their own account.

HR panel and candidate portal accounts are separate (``scope``), so the same
email in both keeps two windows.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

from app.core.config import settings
from app.core.rate_limit import SlidingWindowLimiter, hashed_key

logger = logging.getLogger(__name__)

LOCKED_MESSAGE = "Too many failed sign-in attempts. Please try again in {minutes} minute(s)."


class LoginThrottledError(Exception):
    """Sign-in refused because too many attempts failed recently."""

    def __init__(self, retry_after: float) -> None:
        self.retry_after = max(1, math.ceil(retry_after))
        minutes = max(1, math.ceil(self.retry_after / 60))
        self.message = LOCKED_MESSAGE.format(minutes=minutes)
        super().__init__(self.message)


@dataclass(frozen=True)
class _ScopeLimiters:
    account: SlidingWindowLimiter
    ip: SlidingWindowLimiter


def _build(scope: str) -> _ScopeLimiters:
    window = settings.LOGIN_FAILURE_WINDOW_SECONDS
    return _ScopeLimiters(
        account=SlidingWindowLimiter(
            settings.LOGIN_MAX_FAILURES_PER_ACCOUNT, window, name=f"login-{scope}-account"
        ),
        ip=SlidingWindowLimiter(settings.LOGIN_MAX_FAILURES_PER_IP, window, name=f"login-{scope}-ip"),
    )


HR = "hr"
CANDIDATE = "candidate"
_scopes: dict[str, _ScopeLimiters] = {HR: _build(HR), CANDIDATE: _build(CANDIDATE)}


def _ip_key(ip: str | None) -> str:
    return ip or "unknown"


def ensure_allowed(scope: str, email: str, ip: str | None) -> None:
    """Raise :class:`LoginThrottledError` while the email or the IP is locked."""
    limiters = _scopes[scope]
    account_key = hashed_key(email)
    ip_key = _ip_key(ip)
    waits = []
    if limiters.account.is_limited(account_key):
        waits.append(limiters.account.retry_after(account_key))
    if limiters.ip.is_limited(ip_key):
        waits.append(limiters.ip.retry_after(ip_key))
    if waits:
        raise LoginThrottledError(max(waits))


def record_failure(scope: str, email: str, ip: str | None) -> None:
    """Count one failed password attempt for the email and the IP."""
    limiters = _scopes[scope]
    account_locked = not limiters.account.hit(hashed_key(email))
    ip_locked = not limiters.ip.hit(_ip_key(ip))
    if account_locked or ip_locked:
        # No email in the log: the account key is a hash.
        logger.warning(
            "Sign-in locked after repeated failures: scope=%s ip=%s account_locked=%s ip_locked=%s",
            scope,
            _ip_key(ip),
            account_locked,
            ip_locked,
        )


def record_success(scope: str, email: str) -> None:
    """Clear the account's failure window after a correct password."""
    _scopes[scope].account.clear(hashed_key(email))


def reset() -> None:
    """Forget every window (used by the test suite)."""
    for limiters in _scopes.values():
        limiters.account.reset()
        limiters.ip.reset()
