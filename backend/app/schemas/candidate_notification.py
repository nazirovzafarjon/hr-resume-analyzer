"""Candidate notification emails: what HR sees, and the public link endpoints."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.candidate import CandidateStatus


class CandidateNotificationInfo(BaseModel):
    """The "review started" email of an HR-uploaded application, for HR."""

    #: queued | sending | sent | delivered | bounced | complained | failed |
    #: skipped | not_me | opted_out
    status: str
    #: Why it was skipped or failed (suppressed, bad_email, daily_limit,
    #: duplicate, email_not_configured, provider_<code>, provider_unreachable).
    reason: str | None = None
    email: str
    language: str
    queued_at: datetime | None = None
    sent_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class CandidateUpdateInfo(BaseModel):
    """The newest email about news on an application, for HR."""

    #: status_update | interview_update
    kind: str
    #: scheduled, or one of ``CandidateNotificationInfo.status``.
    status: str
    reason: str | None = None
    #: When a scheduled email leaves (HR can undo the change until then).
    send_after: datetime | None = None
    sent_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class CandidateLinkRequest(BaseModel):
    """A signed token from a candidate email link (never in the API URL)."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=2048)


class CandidateOptOutRequest(CandidateLinkRequest):
    #: ``not_me``: HR has the wrong address. ``unsubscribe``: no more emails.
    reason: Literal["not_me", "unsubscribe"]


class CandidateTrackInterview(BaseModel):
    """An interview that is still ahead."""

    scheduled_at: datetime
    duration_minutes: int
    meeting_link: str | None = None


class CandidateTrackResponse(BaseModel):
    """What the track link shows: this one application, candidate-safe."""

    position: str
    #: ``None`` when the vacancy hides the company name.
    company_name: str | None = None
    status: CandidateStatus
    submitted_at: datetime
    #: Language of the email (the page opens in it unless ``lang`` says otherwise).
    language: str
    #: The address asked for no more of these emails.
    emails_stopped: bool
    #: The application is already linked to a YolLab account.
    linked: bool
    #: Soonest first; empty when HR has since corrected the candidate's address.
    interviews: list[CandidateTrackInterview] = []


class CandidateOptOutResponse(BaseModel):
    status: Literal["not_me", "opted_out"]


class CandidateClaimResponse(BaseModel):
    application_id: int
