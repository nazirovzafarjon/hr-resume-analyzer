"""HR panel notifications: the header inbox and the sidebar badge counts.

Every endpoint uses the HR endpoints' ``AccessScope`` (signed-in, verified
account) and only ever reads or changes the caller's own notifications: no
endpoint takes a user id, and a notification id of another user answers 404
exactly like one that does not exist. See ``app.services.notifications``.

Live updates arrive as ``notification`` frames on the HR support stream
(``GET /api/support/stream``); these endpoints are what the CRM reloads then.
"""

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.dependencies.auth import AccessScope, get_access_scope
from app.schemas.notifications import (
    NotificationPage,
    NotificationSummary,
    NotificationsReadAllRequest,
)
from app.services import notifications as notifications_service

router = APIRouter()

#: Largest id PostgreSQL's ``integer`` holds: a bigger one is a 422, not a 500.
_MAX_ID = 2_147_483_647


def _summary(db: Session, scope: AccessScope) -> NotificationSummary:
    return notifications_service.build_summary(db, user_id=scope.user.id, owner_id=scope.owner_id)


@router.get("/summary", response_model=NotificationSummary)
def get_notification_summary(
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationSummary:
    """Badge counts, the unread count and the newest events."""
    return _summary(db, scope)


@router.get("", response_model=NotificationPage)
def list_notifications(
    before_id: int | None = Query(
        None, gt=0, le=_MAX_ID, description="Return events older than this id (the last one shown)."
    ),
    limit: int = Query(20, ge=1, le=notifications_service.MAX_PAGE_LIMIT),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationPage:
    """Older events, newest first ("Load more" in the panel)."""
    return notifications_service.list_page(db, scope.user.id, before_id=before_id, limit=limit)


@router.post("/read-all", response_model=NotificationSummary)
def mark_all_notifications_read(
    payload: NotificationsReadAllRequest,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationSummary:
    """Mark every event up to ``up_to_id`` read and return the fresh summary.

    Safe to repeat; events newer than ``up_to_id`` stay unread.
    """
    notifications_service.mark_all_read(db, scope.user.id, payload.up_to_id)
    return _summary(db, scope)


@router.delete("/read", response_model=NotificationSummary)
def clear_read_notifications(
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationSummary:
    """Delete every read event ("Clear all") and return the fresh summary.

    Unread events stay. Safe to repeat.
    """
    notifications_service.delete_read(db, scope.user.id)
    return _summary(db, scope)


@router.post("/{notification_id}/read", response_model=NotificationSummary)
def mark_notification_read(
    notification_id: int = Path(gt=0, le=_MAX_ID),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> NotificationSummary:
    """Mark one event read and return the fresh summary. Safe to repeat."""
    if not notifications_service.mark_read(db, scope.user.id, notification_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    return _summary(db, scope)
