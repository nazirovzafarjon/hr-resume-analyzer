"""Pydantic schemas for interviews.

Interviews are plain HR-entered records: fields are validated for shape only.
The ``meeting_link`` HR pastes from Zoom/Google Meet must be a plain
``http(s)`` web address: the CRM, the candidate portal and the bot render it
as a clickable link, so ``javascript:``/``data:`` values are refused on input.
"""

from datetime import datetime
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.interview import InterviewStatus

_LINK_FORBIDDEN_CHARS = frozenset(" \t\r\n\"'<>\\`")


def clean_meeting_link(value: str | None) -> str | None:
    """Blank -> ``None``; otherwise an ``http(s)`` URL with a host, else ``ValueError``."""
    if value is None:
        return None
    link = value.strip()
    if not link:
        return None
    parts = urlsplit(link)
    if (
        parts.scheme.lower() not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
        or any(char in _LINK_FORBIDDEN_CHARS for char in link)
    ):
        raise ValueError("Meeting link must be a web address starting with https://")
    return link


class _MeetingLinkInput(BaseModel):
    """Validates ``meeting_link`` on create/update (never on responses)."""

    @field_validator("meeting_link", check_fields=False)
    @classmethod
    def _check_meeting_link(cls, value: str | None) -> str | None:
        return clean_meeting_link(value)


class InterviewBase(BaseModel):
    """Common interview fields."""

    interviewer: str = Field(min_length=1, max_length=255)
    scheduled_at: datetime
    duration_minutes: int = Field(default=60, ge=5, le=480)
    status: InterviewStatus = InterviewStatus.UPCOMING
    meeting_link: str | None = Field(default=None, max_length=1024)
    notes: str | None = None


class InterviewCreate(_MeetingLinkInput, InterviewBase):
    """Payload for scheduling a new interview for a candidate."""

    candidate_id: int


class InterviewUpdate(_MeetingLinkInput):
    """Fields that can be updated on an interview (all optional).

    Mirrors ``InterviewBase``: interviewer must not be an empty string.
    """

    candidate_id: int | None = None
    interviewer: str | None = Field(default=None, min_length=1, max_length=255)
    scheduled_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=480)
    status: InterviewStatus | None = None
    meeting_link: str | None = Field(default=None, max_length=1024)
    notes: str | None = None


class InterviewResponse(InterviewBase):
    """Interview data returned to clients, enriched with candidate context."""

    id: int
    candidate_id: int
    hr_id: int
    job_id: int
    candidate_name: str
    job_title: str
    company_name: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class InterviewStats(BaseModel):
    """Counts of interviews grouped by status, for the metric cards."""

    total: int
    upcoming: int
    completed: int
    cancelled: int
