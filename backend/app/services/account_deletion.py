"""Self-service account deletion for HR users and candidates.

The database cascades do most of the work:

* **HR user**: their vacancies go with them, and so do the applications,
  interviews and notifications on those. The CV files are taken by the daily
  orphaned-file purge (``app.services.data_retention``).
* **Candidate**: the portal account, its Telegram link and support chats go.
  Applications already sent belong to the hiring team's records: they lose the
  link to the account and are deleted by the normal retention period.

Administrators cannot delete themselves; another administrator removes them.
That keeps at least one administrator without a race between two of them.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.crud import user as user_crud
from app.models.candidate_account import CandidateAccount
from app.models.user import User
from app.services import audit, current_password
from app.services.audit import AuditAction, AuditContext, AuditResource
from app.services.profile import delete_profile_image_file

ADMIN_MESSAGE = "An administrator account can only be deleted by another administrator."


class AccountDeletionError(Exception):
    """The account may not be deleted this way; the message goes to the API."""


def delete_hr_account(db: Session, user: User, password: str | None, context: AuditContext | None = None) -> None:
    """Delete the caller's own HR account and everything it owns."""
    if user.is_superuser:
        raise AccountDeletionError(ADMIN_MESSAGE)
    current_password.require(user, password)
    user_id, image = user.id, user.profile_image
    user_crud.delete_user(db, user)
    delete_profile_image_file(image)
    # No actor and no email: the person asked to be forgotten.
    audit.record(
        db,
        AuditAction.DELETE_USER,
        resource_type=AuditResource.USER,
        resource_id=user_id,
        details={"self_service": True},
        context=context,
    )


def delete_candidate_account(db: Session, candidate: CandidateAccount, password: str | None) -> None:
    """Delete the caller's own candidate account; sent applications stay with the hiring teams."""
    current_password.require(candidate, password)
    image = candidate.profile_image
    db.delete(candidate)
    db.commit()
    delete_profile_image_file(image)
