"""Ties a confirmed email to the person who chose the account's password.

Opening the emailed link (or typing the emailed code) proves who owns the
*address*. It does not prove that the same person started the sign-up: anyone
can register ``victim@company.com`` with a password of their own, and the
victim's click would then activate an account whose password a stranger knows
(security review 2026-12-15).

So confirming an email also needs one of:

* the ``registration_key`` the sign-up returned. The browser that registered
  keeps it, so confirming there stays one click; or
* a password typed at confirmation. The address is already proven, so that
  password becomes the account's password, whatever was chosen at sign-up.

The key is an HMAC over the stored password hash: nothing extra to store, and
it dies by itself as soon as someone registers the address again (bcrypt salts
every hash). On its own it opens nothing.
"""

from __future__ import annotations

import hashlib
import hmac

from app.core.config import settings
from app.core.errors import PasswordRequiredError
from app.core.security import hash_password, verify_password

HR = "hr"
CANDIDATE = "candidate"


def registration_key(kind: str, record_id: int, hashed_password: str | None) -> str:
    """The key that goes back to the browser that registered."""
    message = f"registration-proof:{kind}:{record_id}:{hashed_password or ''}"
    return hmac.new(settings.SECRET_KEY.encode(), message.encode(), hashlib.sha256).hexdigest()


def confirmed_password_hash(
    kind: str,
    record_id: int,
    hashed_password: str | None,
    *,
    key: str | None,
    password: str | None,
) -> str:
    """The password hash the confirmed account must have.

    Returns ``hashed_password`` itself when the key matches or the typed
    password is the registered one, otherwise the hash of the typed password.

    Raises:
        PasswordRequiredError: No matching key and no password.
    """
    if hashed_password and key:
        expected = registration_key(kind, record_id, hashed_password)
        if hmac.compare_digest(expected.encode(), key.encode()):
            return hashed_password
    if not password:
        raise PasswordRequiredError()
    if hashed_password and verify_password(password, hashed_password):
        return hashed_password
    return hash_password(password)
