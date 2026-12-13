"""Google sign-in on an account whose email was never confirmed.

Google sign-in links to an existing account by email. If that account's
address was never verified, whoever created it never proved they own the
address, and a candidate can still register with someone else's email. The
real owner then signs in with Google and the account becomes verified, while
the stranger's password, sessions and Telegram link would keep working: a
pre-registration account takeover (security audit 2026-12-13).

So before such an account is linked, everything the unproven creator could
still use is removed: the local password, every issued session, the Telegram
link, a pending email change and, for HR, a saved AI provider (it could
point at the stranger's own endpoint and receive every CV). Data stays; the
owner can set a password later through "forgot password".
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.candidate_account import CandidateAccount
from app.models.user import User

logger = logging.getLogger(__name__)


def reclaim_for_google(
    db: Session, account: User | CandidateAccount | None, google_id: str
) -> datetime | None:
    """Clear an unverified, not-yet-Google-linked account before Google takes it.

    Returns the session cutoff when sessions were revoked (``None`` otherwise):
    the owner's new session must be stamped with it, because the cutoff is
    rounded up to the next second and would reject a token issued in the
    same second.
    """
    if account is None or account.is_email_verified or account.google_id == google_id:
        return None
    if account.google_id is not None:
        # Linked to another Google identity already: the CRUD keeps that link.
        return None

    # Imported here: these modules import the auth services themselves.
    from app.services import email_change
    from app.services.telegram import linking

    account.hashed_password = None
    if isinstance(account, User):
        from app.core.token_registry import revoke_sessions_before
        from app.crud import ai_provider_config as ai_provider_crud

        db.commit()
        cutoff = revoke_sessions_before(account.id, db=db)
        ai_provider_crud.delete_config(db, account.id)
    else:
        from app.services.candidate_auth import _revocation_cutoff

        cutoff = _revocation_cutoff()
        account.password_changed_at = cutoff
        db.commit()
    linking.unlink(db, account)
    email_change.cancel(db, account)
    logger.warning(
        "Google sign-in took over an unverified %s account id=%s: password, sessions and links cleared",
        "HR" if isinstance(account, User) else "candidate",
        account.id,
    )
    return cutoff
