"""Changing a signed-in account's email, confirmed by a code sent to the new address.

The account email is the sign-in name, the address password resets go to,
and the key Google sign-in links accounts by. Changing it at once (as the
profile endpoints used to) let anyone claim an address they do not own: put
``victim@company.com`` on your own account, and when the victim later signs
in with Google, they land in an account whose password you know (security
audit 2026-12-13).

Now the new address waits in ``email_change_requests`` and a 6-digit code is
mailed to it; only that code switches the email. Until then the account is
untouched and stays usable. Asking for the change needs the current password,
and the switch ends every older session and tells the old address, so a stolen
session cannot quietly carry the account off (security review 2026-12-15). The same rules as registration codes apply:
bcrypt-hashed, ``EMAIL_VERIFICATION_CODE_EXPIRE_MINUTES``,
``EMAIL_VERIFICATION_MAX_ATTEMPTS``, and requests are paced per account.

Works for HR users (``HR``) and Candidate Portal accounts (``CANDIDATE``).
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import TypeVar

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import SlidingWindowLimiter
from app.core.security import hash_password, verify_password
from app.crud import candidate_account as candidate_crud
from app.crud import user as user_crud
from app.crud.query_utils import take_attempt
from app.models.candidate_account import CandidateAccount
from app.models.email_change_request import EmailChangeRequest
from app.models.user import User
from app.services import current_password as current_password_service
from app.services import email as email_service
from app.services.email_verification import generate_code

logger = logging.getLogger(__name__)

HR = "hr"
CANDIDATE = "candidate"

#: Code emails one account may ask for per hour (each goes to an address the
#: caller typed, so this also caps mail sent to strangers).
CHANGE_REQUESTS_PER_HOUR = 5

EMAIL_TAKEN_MESSAGE = "An account with this email already exists."
INVALID_CODE_MESSAGE = "This code is invalid or has expired. Request a new one."
TOO_MANY_ATTEMPTS_MESSAGE = "Too many wrong codes. Request a new one."
NO_PENDING_MESSAGE = "There is no email change waiting for a code."
DELIVERY_FAILED_MESSAGE = "We couldn't send the code to that address. Please try again later."
THROTTLED_MESSAGE = "Too many email change requests. Please try again in {minutes} minute(s)."


class EmailChangeError(Exception):
    """A refused email change; ``status_code`` and ``message`` go to the API."""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        self.retry_after = retry_after


_limiters = {
    kind: SlidingWindowLimiter(CHANGE_REQUESTS_PER_HOUR, 60 * 60, name=f"email-change-{kind}")
    for kind in (HR, CANDIDATE)
}

Account = User | CandidateAccount
#: The same kind of account in and out (an HR user stays a ``User``).
AccountT = TypeVar("AccountT", User, CandidateAccount)


def _kind_of(account: Account) -> str:
    return HR if isinstance(account, User) else CANDIDATE


def _owner_filter(account: Account):
    if isinstance(account, User):
        return EmailChangeRequest.user_id == account.id
    return EmailChangeRequest.candidate_account_id == account.id


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _email_taken(db: Session, account: Account, email: str) -> bool:
    other: Account | None
    if isinstance(account, User):
        other = user_crud.get_user_by_email(db, email)
    else:
        other = candidate_crud.get_by_email(db, email)
    return other is not None and other.id != account.id


def get_pending(db: Session, account: Account) -> EmailChangeRequest | None:
    """The account's live (unexpired) request, or ``None``."""
    request = db.execute(select(EmailChangeRequest).where(_owner_filter(account))).scalar_one_or_none()
    if request is None or _aware(request.expires_at) <= _now():
        return None
    return request


def pending_email(db: Session, account: Account) -> str | None:
    """The address waiting for its code, for the profile responses."""
    request = get_pending(db, account)
    return request.new_email if request is not None else None


def request_change(
    db: Session, account: Account, new_email: str, current_password: str | None = None
) -> bool:
    """Mail a code to ``new_email``; ``False`` when it already is the account's email.

    Asking again replaces the previous request (new code, new address).

    Raises:
        EmailChangeError: 400 for a missing/wrong current password or an
            address of another account, 429 when asked too often, 503 when the
            code cannot be sent.
    """
    email = new_email.strip().lower()
    if email == (account.email or "").strip().lower():
        cancel(db, account)
        return False
    try:
        current_password_service.require(account, current_password)
    except current_password_service.CurrentPasswordError as exc:
        raise EmailChangeError(exc.message, exc.status_code, exc.retry_after) from exc
    if _email_taken(db, account, email):
        raise EmailChangeError(EMAIL_TAKEN_MESSAGE)

    limiter = _limiters[_kind_of(account)]
    key = str(account.id)
    if not limiter.check(key):
        wait = max(1, math.ceil(limiter.retry_after(key)))
        raise EmailChangeError(
            THROTTLED_MESSAGE.format(minutes=max(1, math.ceil(wait / 60))), status_code=429, retry_after=wait
        )

    code = generate_code()
    request = db.execute(select(EmailChangeRequest).where(_owner_filter(account))).scalar_one_or_none()
    if request is None:
        request = EmailChangeRequest(
            user_id=account.id if isinstance(account, User) else None,
            candidate_account_id=account.id if isinstance(account, CandidateAccount) else None,
        )
        db.add(request)
    request.new_email = email
    request.code_hash = hash_password(code)
    request.attempts = 0
    request.expires_at = _now() + timedelta(minutes=settings.EMAIL_VERIFICATION_CODE_EXPIRE_MINUTES)
    db.commit()

    delivery = email_service.send_email_change_code_email(email, code)
    if not delivery.success:
        cancel(db, account)
        if settings.DEBUG:
            logger.warning("Email change code for account %s: %s (delivery unavailable)", account.id, code)
        raise EmailChangeError(DELIVERY_FAILED_MESSAGE, status_code=503)
    logger.info("Email change code sent: kind=%s account=%s", _kind_of(account), account.id)
    return True


def _end_sessions(db: Session, account: Account) -> datetime:
    """End every session and unused reset link of the account; return the cutoff.

    Links mailed to the *old* address must not open the account any more.
    """
    if isinstance(account, User):
        from app.core.token_registry import revoke_sessions_before

        return revoke_sessions_before(account.id, db=db)
    from app.services.candidate_auth import _revocation_cutoff

    cutoff = _revocation_cutoff()
    account.password_changed_at = cutoff
    db.commit()
    return cutoff


def confirm_change(db: Session, account: AccountT, code: str) -> tuple[AccountT, datetime]:
    """Switch the account to the pending address when ``code`` is right.

    Returns the account and the cutoff its older sessions ended at: the
    caller's new session must be stamped with it.

    Raises:
        EmailChangeError: 400 for a missing/expired/wrong code or an address
            taken in the meantime.
    """
    request = get_pending(db, account)
    if request is None:
        raise EmailChangeError(NO_PENDING_MESSAGE)
    # Counted before the code is checked, so parallel guesses cannot share one attempt.
    if not take_attempt(db, EmailChangeRequest, request.id, settings.EMAIL_VERIFICATION_MAX_ATTEMPTS):
        raise EmailChangeError(TOO_MANY_ATTEMPTS_MESSAGE)
    db.refresh(request)
    if not verify_password((code or "").strip(), request.code_hash):
        if request.attempts >= settings.EMAIL_VERIFICATION_MAX_ATTEMPTS:
            raise EmailChangeError(TOO_MANY_ATTEMPTS_MESSAGE)
        raise EmailChangeError(INVALID_CODE_MESSAGE)

    new_email = request.new_email
    if _email_taken(db, account, new_email):
        cancel(db, account)
        raise EmailChangeError(EMAIL_TAKEN_MESSAGE)
    old_email = account.email
    account.email = new_email
    # The new address has just been proven, which is what "verified" means.
    account.is_email_verified = True
    db.delete(request)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EmailChangeError(EMAIL_TAKEN_MESSAGE) from exc
    cutoff = _end_sessions(db, account)
    db.refresh(account)
    logger.info(
        "Account email changed: kind=%s account=%s from=%s",
        _kind_of(account),
        account.id,
        email_service._mask_email(old_email),
    )
    return account, cutoff


def cancel(db: Session, account: Account) -> None:
    """Drop the account's pending request, if any."""
    request = db.execute(select(EmailChangeRequest).where(_owner_filter(account))).scalar_one_or_none()
    if request is not None:
        db.delete(request)
        db.commit()


def reset_rate_limits() -> None:
    """Forget the per-account windows (used by the test suite)."""
    for limiter in _limiters.values():
        limiter.reset()
