"""HR panel notifications: sidebar badge counts and the header bell.

Both endpoints use the HR endpoints' ``AccessScope`` (signed-in, verified
account; an HR user's own jobs, or the organisation for an admin session). The
read marker they move is always the caller's own: no endpoint takes a user id.
See ``app.services.notifications`` for how events and read state work.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import AccessScope, get_access_scope
from app.schemas.notifications import NotificationSummary, NotificationsSeenRequest
from app.services import notifications as notifications_service

router = APIRouter()


@router.get("/summary", response_model=NotificationSummary)
def get_notification_summary(
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationSummary:
    """Badge counts and the most recent events (polled by the CRM every 60s)."""
    return notifications_service.build_summary(
        db, owner_id=scope.owner_id, seen_at=scope.user.notifications_seen_at
    )


@router.post("/seen", response_model=NotificationSummary)
def mark_notifications_seen(
    payload: NotificationsSeenRequest,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationSummary:
    """Mark the events the user was shown as read and return the fresh summary.

    ``seen_until`` is the ``as_of`` of the summary the bell displayed. Safe to
    repeat: the marker never moves backwards or past the server clock.
    """
    seen_at = notifications_service.mark_seen(db, scope.user.id, payload.seen_until)
    return notifications_service.build_summary(db, owner_id=scope.owner_id, seen_at=seen_at)
