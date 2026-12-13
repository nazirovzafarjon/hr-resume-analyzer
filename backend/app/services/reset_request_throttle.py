"""Pace of "forgot password" requests (HR panel and Candidate Portal).

Without a limit, anyone could make the platform send an unlimited number of
reset emails to any address (mail bombing a person, burning the Resend quota
and the sender's reputation). Two sliding windows, shared through Redis by
every worker (app.core.rate_limit):

* per address: ``RESET_REQUESTS_PER_ADDRESS`` requests for one email within
  ``RESET_REQUEST_WINDOW_SECONDS``. Counted for unknown emails exactly like
  real ones, so the 429 never reveals whether an account exists. The email is
  stored only as a hash.
* per client: ``RESET_REQUESTS_PER_CLIENT`` requests from one IP across any
  emails in the same window (one script spraying many addresses).

HR and candidate accounts are separate (``scope``), like the sign-in guard.
"""

from __future__ import annotations

import math

from app.core.rate_limit import SlidingWindowLimiter, hashed_key

HR = "hr"
CANDIDATE = "candidate"

RESET_REQUESTS_PER_ADDRESS = 3
RESET_REQUESTS_PER_CLIENT = 10
RESET_REQUEST_WINDOW_SECONDS = 60 * 60

THROTTLED_MESSAGE = "Too many password reset requests. Please try again in {minutes} minute(s)."


class ResetRequestThrottledError(Exception):
    """A reset email was asked for too often from this address or client."""

    def __init__(self, retry_after: float) -> None:
        self.retry_after = max(1, math.ceil(retry_after))
        self.message = THROTTLED_MESSAGE.format(minutes=max(1, math.ceil(self.retry_after / 60)))
        super().__init__(self.message)


def _limiters(scope: str) -> tuple[SlidingWindowLimiter, SlidingWindowLimiter]:
    return (
        SlidingWindowLimiter(
            RESET_REQUESTS_PER_ADDRESS, RESET_REQUEST_WINDOW_SECONDS, name=f"reset-request-{scope}-address"
        ),
        SlidingWindowLimiter(
            RESET_REQUESTS_PER_CLIENT, RESET_REQUEST_WINDOW_SECONDS, name=f"reset-request-{scope}-client"
        ),
    )


_scopes = {HR: _limiters(HR), CANDIDATE: _limiters(CANDIDATE)}


def check(scope: str, email: str, ip: str | None) -> None:
    """Count one reset request; raise :class:`ResetRequestThrottledError` over a limit."""
    by_address, by_client = _scopes[scope]
    client_key = hashed_key(ip or "unknown")
    if not by_client.check(client_key):
        raise ResetRequestThrottledError(by_client.retry_after(client_key))
    address_key = hashed_key(email)
    if not by_address.check(address_key):
        raise ResetRequestThrottledError(by_address.retry_after(address_key))


def reset() -> None:
    """Forget every window (used by the test suite)."""
    for limiters in _scopes.values():
        for limiter in limiters:
            limiter.reset()
