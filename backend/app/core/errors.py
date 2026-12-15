"""Application-wide, machine-readable error signals.

First case: an authenticated account whose email is not verified
trying to use its HR or Candidate panel. The guards raise
:class:`EmailVerificationRequiredError` and ``app.main`` renders it as::

    HTTP 403
    {"detail": "Email verification is required to continue.",
     "code": "EMAIL_VERIFICATION_REQUIRED"}

The ``code`` lets the frontend show the "verify your email" UI instead of a
generic "Forbidden" message.

Second case: an email confirmed outside the browser that registered, without a
password (see ``app.services.registration_proof``)::

    HTTP 409
    {"detail": "...", "code": "PASSWORD_REQUIRED"}

The link or code stays valid; the frontend asks for a password and repeats the
request with it.
"""

from __future__ import annotations

#: Machine-readable code returned with the 403 (see module docstring).
EMAIL_VERIFICATION_REQUIRED = "EMAIL_VERIFICATION_REQUIRED"

EMAIL_VERIFICATION_REQUIRED_MESSAGE = "Email verification is required to continue."


class EmailVerificationRequiredError(Exception):
    """An unverified account tried to create/use a panel (-> 403)."""

    code = EMAIL_VERIFICATION_REQUIRED

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or EMAIL_VERIFICATION_REQUIRED_MESSAGE)


#: Machine-readable code returned with the 409 (see module docstring).
PASSWORD_REQUIRED = "PASSWORD_REQUIRED"

PASSWORD_REQUIRED_MESSAGE = "Enter a password for your account to finish confirming your email."


class PasswordRequiredError(Exception):
    """The address is proven, but not who chose the account's password (-> 409)."""

    code = PASSWORD_REQUIRED

    def __init__(self) -> None:
        super().__init__(PASSWORD_REQUIRED_MESSAGE)
