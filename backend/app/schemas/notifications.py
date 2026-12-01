"""Pydantic schemas for the HR panel's notification bell and sidebar badges.

Only what the CRM shows is exposed: ids it navigates with, the candidate's
name and the vacancy title. No contact details, resume content, internal
columns or URLs leave the server; the CRM builds every link itself from the
event type and id.
"""

import enum
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, Field


class NotificationType(str, enum.Enum):
    """Kinds of events the bell lists."""

    NEW_APPLICATION = "new_application"
    AI_ANALYSIS_COMPLETED = "ai_analysis_completed"
    INTERVIEW_UPCOMING = "interview_upcoming"


class NotificationItem(BaseModel):
    """One recent event, derived from an existing row (no notification table)."""

    #: Stable across refreshes, e.g. ``new_application:42`` (React key).
    id: str
    type: NotificationType
    #: When the event happened (UTC); it is unread if after the user's read marker.
    occurred_at: datetime
    is_read: bool
    application_id: int
    #: Set for ``interview_upcoming`` only.
    interview_id: int | None = None
    candidate_name: str
    position: str
    #: Interview start (UTC), for ``interview_upcoming`` only.
    scheduled_at: datetime | None = None
    #: Overall AI score (0-100), for ``ai_analysis_completed`` only.
    ai_score: int | None = None


class NotificationSummary(BaseModel):
    """Badge counts and the recent events for the signed-in HR user's scope."""

    #: Applications HR has not reviewed yet (``application_status = new``).
    new_applications_count: int
    #: Upcoming interviews starting within the next 24 hours.
    upcoming_interviews_count: int
    #: Events in the look-back window that happened after the read marker.
    unread_count: int
    #: The instant this summary is settled up to. Send it back to
    #: ``POST /notifications/seen`` after showing the list, so only events the
    #: user could have seen are marked read.
    as_of: datetime
    notifications: list[NotificationItem]


class NotificationsSeenRequest(BaseModel):
    """Mark the events up to ``seen_until`` (an ``as_of`` the server sent) as read."""

    seen_until: AwareDatetime = Field(
        description="The `as_of` of the summary the user saw; must include a timezone."
    )
