"""Pydantic schemas for applications (and the candidates they become).

An ``Application`` row is one submission: the list payload is what the Applications
menu renders, the detail payload adds the submitted answers, the stored AI
analysis and the candidate's interviews. The AI-owned fields
(``ai_score``/``ai_analysis_details``/``analysis_status``) are server-managed —
they are returned to clients but never accepted from them.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.schemas.candidate_notification import CandidateNotificationInfo, CandidateUpdateInfo
from app.models.interview import InterviewStatus as InterviewSessionStatus
from app.models.application import (
    SOURCE_FORM,
    SOURCE_MANUAL,
    AnalysisStatus,
    ApplicationStatus,
    HiringStatus,
    InterviewStatus,
)
from app.schemas.application_analysis import ApplicationAnalysis


class ApplicationBase(BaseModel):
    """Common application/candidate fields."""

    name: str = Field(min_length=1)
    email: str
    resume_path: str = ""


class ApplicationCreate(ApplicationBase):
    """Server-side payload for creating an application.

    Used by the public form, the Telegram flow and the services, which set
    ``resume_path`` to the server-generated name of a file they stored. Never
    bind it to a request body: use :class:`ApplicationManualCreate`.
    """

    #: How the application arrived (``app.models.application.APPLICATION_SOURCES``).
    source: str = SOURCE_FORM


class ApplicationManualCreate(BaseModel):
    """Body of ``POST /applications`` (HR records an application by hand).

    Only the candidate's name and email. ``resume_path`` is not accepted: it
    must only ever hold a name the server generated for an uploaded file, or
    a client could point the application at another tenant's stored CV.
    Unknown fields are rejected (422) rather than silently dropped.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=255)
    email: EmailStr = Field(max_length=255)

    def to_create(self) -> ApplicationCreate:
        return ApplicationCreate(name=self.name, email=str(self.email), source=SOURCE_MANUAL)


class _PresentFieldsNotNull(BaseModel):
    """Optional PATCH fields that may be omitted but never sent as ``null``.

    The columns are NOT NULL, so an explicit ``null`` must be a 422, not an
    IntegrityError (500) at commit time.
    """

    @model_validator(mode="after")
    def _reject_explicit_null(self):
        nulls = sorted(name for name in self.model_fields_set if getattr(self, name) is None)
        if nulls:
            raise ValueError(f"These fields cannot be null: {', '.join(nulls)}")
        return self


class ApplicationUpdate(_PresentFieldsNotNull):
    """Body of ``PATCH /applications/{id}``: the fields HR may change.

    The candidate's name and email and the HR-owned statuses only. The AI
    result (``ai_score``/``ai_analysis_details``/``analysis_status``) is
    written by the analysis service, ``resume_path`` only by the upload code
    and ``candidate_at`` by the convert-to-candidate endpoint, so a request
    carrying any of them (or any other unknown field) is rejected with 422.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    email: EmailStr | None = Field(default=None, max_length=255)
    application_status: ApplicationStatus | None = None
    hiring_status: HiringStatus | None = None
    interview_status: InterviewStatus | None = None


class ApplicationServerUpdate(ApplicationUpdate):
    """Server-side update: :class:`ApplicationUpdate` plus the fields only the
    server writes. For services and workers; never bind it to a request body."""

    resume_path: str | None = None
    ai_score: float | None = None
    ai_analysis_details: dict[str, Any] | None = None
    analysis_status: AnalysisStatus | None = None


class ApplicationAnalyzeRequest(BaseModel):
    """Body of ``POST /applications/{id}/analyze``.

    ``force`` re-runs the analysis for an application that already has one
    ("Analyze again"). Without it an existing result is reused and the AI
    provider is not called again.
    """

    force: bool = False


# Auto-analyze batch schemas

class AutoAnalyzeFilterOption(BaseModel):
    """A company/position pair that has eligible applications."""

    company_name: str
    position: str
    count: int


class AutoAnalyzeAvailableResponse(BaseModel):
    """Response for GET /applications/auto-analyze/available."""

    #: Eligible applications matching the requested filters.
    count: int
    #: Choices for the Company/Position filters (all eligible applications).
    options: list[AutoAnalyzeFilterOption] = []


def _blank_to_none(value: str | None) -> str | None:
    """Treat "" (the UI's "All") like an absent filter."""
    if value is None:
        return None
    value = value.strip()
    return value or None


class AutoAnalyzeStartRequest(BaseModel):
    """Request body for POST /applications/auto-analyze.

    ``count`` and ``order`` are required choices in the UI; ``company``,
    ``position`` and ``job_id`` are optional filters (omitted/empty = all).
    """

    count: int = Field(ge=1, le=1000)
    order: str = Field(default="oldest", pattern="^(oldest|newest)$")
    job_id: int | None = None
    company: str | None = Field(default=None, max_length=255)
    position: str | None = Field(default=None, max_length=255)

    @field_validator("company", "position")
    @classmethod
    def _normalise_filter(cls, value: str | None) -> str | None:
        return _blank_to_none(value)


class AutoAnalyzeStartResponse(BaseModel):
    """Response for POST /applications/auto-analyze."""

    batch_id: int
    requested_count: int
    selected_count: int
    #: Eligible applications matching the filters when the batch was created.
    available_count: int
    #: Eligible applications left for a later run (available - selected).
    remaining_count: int
    status: str


class AutoAnalyzeProgressResponse(BaseModel):
    """Response for GET /applications/auto-analyze/{batch_id}."""

    batch_id: int
    status: str
    total: int
    processed: int
    successful: int
    failed: int
    skipped: int = 0
    remaining: int
    current_application_id: int | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None


class ApplicationItemResponse(BaseModel):
    """Application/candidate row as returned by the list endpoint.

    Enriched with the owning job's company/position so the Applications list
    needs no second request; the heavy analysis payload stays in the detail
    response.
    """

    id: int
    job_id: int
    name: str
    email: str
    resume_path: str
    ai_score: float
    application_status: ApplicationStatus
    analysis_status: AnalysisStatus
    analysis_error: str | None = None
    analysis_started_at: datetime | None = None
    hiring_status: HiringStatus
    interview_status: InterviewStatus
    is_candidate: bool
    candidate_at: datetime | None = None
    #: form | manual | hr_upload
    source: str = SOURCE_FORM
    #: When the candidate was told about an HR-created application (None = not yet).
    candidate_notified_at: datetime | None = None
    #: The "review started" email of an HR upload (None = none was attempted).
    candidate_notification: CandidateNotificationInfo | None = None
    #: The newest email about news on the application (None = none yet).
    candidate_update: CandidateUpdateInfo | None = None
    created_at: datetime
    submitted_at: datetime
    company_name: str
    position: str

    model_config = ConfigDict(from_attributes=True)


class ApplicantAnswer(BaseModel):
    """One answer the applicant submitted through the public form."""

    field_id: str = ""
    key: str = ""
    label: str = ""
    type: str = ""
    value: Any = None

    model_config = ConfigDict(from_attributes=True)


class ApplicationInterviewSummary(BaseModel):
    """Interview booked for a candidate (summary for the candidate page)."""

    id: int
    interviewer: str
    scheduled_at: datetime
    status: InterviewSessionStatus
    notes: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ApplicationDetailResponse(ApplicationItemResponse):
    """Full application/candidate record.

    Adds the submitted form answers, a browser-usable resume URL, the analysis
    stored in PostgreSQL and the candidate's interviews. Nothing here triggers
    AI work — ``GET`` requests only read what the last analysis stored.
    """

    resume_url: str | None = None
    responses: list[ApplicantAnswer] = Field(default_factory=list)
    analysis: ApplicationAnalysis | None = None
    interviews: list[ApplicationInterviewSummary] = Field(default_factory=list)
