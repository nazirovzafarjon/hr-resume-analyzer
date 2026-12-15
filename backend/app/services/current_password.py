"""Re-authentication with the current password before a sensitive change.

A signed-in session alone must not be enough to take an account over for good:
whoever holds a stolen access token could otherwise move the account to their
own address and reset the password (security review 2026-12-15). Changing the
email or the password therefore asks for the current password, and wrong ones
are limited per account, so a stolen session cannot be used to guess it.

A Google-only account has no password to ask for. It has to add one first
through "forgot password", which proves access to the current address.
"""

from __future__ import annotations

import math

from app.core.config import settings
from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import verify_password
from app.models.candidate_account import CandidateAccount
from app.models.user import User

REQUIRED_MESSAGE = "Enter your current password to make this change."
WRONG_MESSAGE = "Current password is incorrect"
NO_PASSWORD_MESSAGE = (
    "This account signs in with Google and has no password yet. "
    'Set one with "Forgot password" first.'
)
THROTTLED_MESSAGE = "Too many wrong passwords. Please try again in {minutes} minute(s)."


class CurrentPasswordError(Exception):
    """The change was refused; ``status_code`` and ``message`` go to the API."""

    def __init__(self, message: str, status_code: int = 400, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


_failures = SlidingWindowLimiter(
    settings.LOGIN_MAX_FAILURES_PER_ACCOUNT,
    settings.LOGIN_FAILURE_WINDOW_SECONDS,
    name="current-password-failures",
)


def require(account: User | CandidateAccount, password: str | None) -> None:
    """Return when ``password`` is the account's current one.

    Raises:
        CurrentPasswordError: 400 when it is missing, wrong or the account has
            none; 429 after too many wrong ones.
    """
    if account.hashed_password is None:
        raise CurrentPasswordError(NO_PASSWORD_MESSAGE)
    if not password:
        raise CurrentPasswordError(REQUIRED_MESSAGE)
    key = f"{'hr' if isinstance(account, User) else 'candidate'}-{account.id}"
    if _failures.is_limited(key):
        wait = max(1, math.ceil(_failures.retry_after(key)))
        raise CurrentPasswordError(
            THROTTLED_MESSAGE.format(minutes=max(1, math.ceil(wait / 60))),
            status_code=429,
            retry_after=wait,
        )
    if not verify_password(password, account.hashed_password):
        _failures.hit(key)
        raise CurrentPasswordError(WRONG_MESSAGE)
    _failures.clear(key)
