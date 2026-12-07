"""Pydantic schemas for the HR panel's notification inbox and sidebar badges.

Only what the CRM shows is exposed: the event type, the ids it navigates with
and a small display snapshot (candidate name, vacancy title, status, score).
No contact details, resume content, internal columns or URLs leave the
server; the CRM builds every link itself from the event type and ids.
"""

import enum
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class NotificationType(str, enum.Enum):
    """Kinds of events the inbox lists."""

    # Applications
    APPLICATION_RECEIVED = "application_received"
    APPLICATION_CREATED = "application_created"
    APPLICATION_STATUS_CHANGED = "application_status_changed"
    APPLICATION_UPDATED = "application_updated"
    APPLICATION_DELETED = "application_deleted"
    CANDIDATE_CONVERTED = "candidate_converted"
    # AI
    AI_ANALYSIS_COMPLETED = "ai_analysis_completed"
    AI_ANALYSIS_FAILED = "ai_analysis_failed"
    AI_BATCH_STARTED = "ai_batch_started"
    AI_BATCH_COMPLETED = "ai_batch_completed"
    # Jobs
    JOB_CREATED = "job_created"
    JOB_UPDATED = "job_updated"
    JOB_DELETED = "job_deleted"
    # Interviews
    INTERVIEW_SCHEDULED = "interview_scheduled"
    INTERVIEW_RESCHEDULED = "interview_rescheduled"
    INTERVIEW_UPDATED = "interview_updated"
    INTERVIEW_COMPLETED = "interview_completed"
    INTERVIEW_CANCELLED = "interview_cancelled"
    INTERVIEW_DELETED = "interview_deleted"
    INTERVIEW_UPCOMING = "interview_upcoming"
    # Account
    PASSWORD_CHANGED = "password_changed"
    TELEGRAM_LINKED = "telegram_linked"
    TELEGRAM_UNLINKED = "telegram_unlinked"


class NotificationData(BaseModel):
    """Display snapshot taken when the event happened (every field optional)."""

    model_config = ConfigDict(extra="ignore")

    candidate_name: str | None = None
    position: str | None = None
    company: str | None = None
    #: Which status changed (``application_status``, ``hiring_status``, ``interview_status``).
    field: str | None = None
    #: The new status value.
    status: str | None = None
    #: Overall AI score (0-100).
    score: int | None = None
    #: Interview start (UTC ISO 8601).
    scheduled_at: str | None = None
    #: Batch sizes.
    total: int | None = None
    succeeded: int | None = None
    failed: int | None = None


class NotificationItem(BaseModel):
    """One event in the signed-in user's inbox."""

    id: int
    type: NotificationType
    created_at: datetime
    is_read: bool
    #: True when the recipient did it themselves (the CRM shows no pop-up then).
    is_own: bool
    #: Display name of another user who did it (an administrator); else null.
    actor_name: str | None = None
    job_id: int | None = None
    application_id: int | None = None
    interview_id: int | None = None
    data: NotificationData


class NotificationSummary(BaseModel):
    """Badge counts and the newest events for the signed-in HR user."""

    #: Applications HR has not reviewed yet (``application_status = new``).
    new_applications_count: int
    #: Upcoming interviews starting within the next 24 hours.
    upcoming_interviews_count: int
    #: The caller's unread events.
    unread_count: int
    notifications: list[NotificationItem]
    #: More (older) events exist: page with ``GET /notifications?before_id=``.
    has_more: bool


class NotificationPage(BaseModel):
    """Older events, newest first (keyset pagination)."""

    notifications: list[NotificationItem]
    has_more: bool


class NotificationsReadAllRequest(BaseModel):
    """Mark every event up to ``up_to_id`` (the newest one the user saw) as read.

    The bound keeps an event that arrived after the list was shown unread.
    """

    up_to_id: int = Field(gt=0, le=2_147_483_647)
