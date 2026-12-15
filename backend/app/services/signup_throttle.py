"""Pace of sign-ups and of wrong verification codes (HR panel and Candidate Portal).

Registering is public and sends an email to whatever address was typed, so
without a limit one script could mail-bomb a person, burn the Resend quota and
fill the database. Every HR sign-up also issues a *new* 6-digit code with a
fresh set of attempts, so an unlimited sign-up is an unlimited code guess
(security review 2026-12-15).

Sliding windows, shared through Redis by every worker (app.core.rate_limit):

* sign-ups: ``SIGNUPS_PER_ADDRESS`` for one email and ``SIGNUPS_PER_CLIENT``
  from one IP per hour;
* wrong codes: ``CODE_FAILURES_PER_ADDRESS`` for one email and
  ``CODE_FAILURES_PER_CLIENT`` from one IP per hour. They outlive the code, so
  asking for a new one does not buy new guesses. The emailed link carries a
  256-bit token and is never blocked by them: guessing codes cannot lock the
  owner out.

Emails are stored only as hashes and unknown addresses count like real ones.
"""

from __future__ import annotations

import math

from app.core.rate_limit import SlidingWindowLimiter, hashed_key

HR = "hr"
CANDIDATE = "candidate"

WINDOW_SECONDS = 60 * 60
SIGNUPS_PER_ADDRESS = 5
#: Generous enough for an office or a classroom behind one address.
SIGNUPS_PER_CLIENT = 20
CODE_FAILURES_PER_ADDRESS = 10
CODE_FAILURES_PER_CLIENT = 30

SIGNUP_MESSAGE = "Too many sign-up attempts. Please try again in {minutes} minute(s)."
CODE_MESSAGE = (
    "Too many wrong codes. Use the link in the email, or try again in {minutes} minute(s)."
)


class SignupThrottledError(Exception):
    """Too many sign-ups or wrong codes for this address or client (-> 429)."""

    def __init__(self, message: str, retry_after: float) -> None:
        self.retry_after = max(1, math.ceil(retry_after))
        self.message = message.format(minutes=max(1, math.ceil(self.retry_after / 60)))
        super().__init__(self.message)


_signup_address = {
    scope: SlidingWindowLimiter(SIGNUPS_PER_ADDRESS, WINDOW_SECONDS, name=f"signup-{scope}-address")
    for scope in (HR, CANDIDATE)
}
_signup_client = {
    scope: SlidingWindowLimiter(SIGNUPS_PER_CLIENT, WINDOW_SECONDS, name=f"signup-{scope}-client")
    for scope in (HR, CANDIDATE)
}
# Only HR sign-ups use a code; candidates confirm with the link alone.
_code_address = SlidingWindowLimiter(
    CODE_FAILURES_PER_ADDRESS, WINDOW_SECONDS, name="signup-code-address"
)
_code_client = SlidingWindowLimiter(CODE_FAILURES_PER_CLIENT, WINDOW_SECONDS, name="signup-code-client")


def _client_key(ip: str | None) -> str:
    return hashed_key(ip or "unknown")


def check_signup(scope: str, email: str, ip: str | None) -> None:
    """Count one sign-up; raise :class:`SignupThrottledError` over a limit."""
    for limiter, key in (
        (_signup_client[scope], _client_key(ip)),
        (_signup_address[scope], hashed_key(email)),
    ):
        if not limiter.check(key):
            raise SignupThrottledError(SIGNUP_MESSAGE, limiter.retry_after(key))


def ensure_code_allowed(email: str, ip: str | None) -> None:
    """Raise :class:`SignupThrottledError` while the email or the IP has too many wrong codes."""
    for limiter, key in ((_code_client, _client_key(ip)), (_code_address, hashed_key(email))):
        if limiter.is_limited(key):
            raise SignupThrottledError(CODE_MESSAGE, limiter.retry_after(key))


def record_code_failure(email: str, ip: str | None) -> None:
    """Count one wrong code for the email and the IP."""
    _code_client.hit(_client_key(ip))
    _code_address.hit(hashed_key(email))
