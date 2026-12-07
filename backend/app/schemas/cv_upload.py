"""Schemas for HR CV upload: the draft HR reviews and the confirm request."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

#: What happened to the AI read of the CV (the CRM explains each to HR).
CVAIStatus = Literal["completed", "no_text", "limit_reached", "not_configured", "failed"]
#: Whether mail to the found email can be delivered (format + DNS).
CVEmailStatus = Literal["ok", "missing", "invalid", "no_mail_server", "unknown"]
CVDraftField = Literal["name", "email", "phone", "years_of_experience"]

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PHONE_RE = re.compile(r"^[+0-9()\-\s.]{6,32}$")


class CVDuplicate(BaseModel):
    """An earlier application of the same HR user with the same email."""

    application_id: int
    job_id: int
    position: str
    company_name: str
    submitted_at: datetime
    #: True when it is for the job the CV is being uploaded to.
    same_job: bool


class CVDraftResponse(BaseModel):
    """``POST /applications/parse-cv``: a draft, nothing is saved yet."""

    #: Signed reference to the stored file; send it back to confirm.
    draft_token: str
    expires_at: datetime
    job_id: int
    #: The uploaded file's own name, for display only.
    file_name: str
    #: False for scanned PDFs, legacy .doc and files without a text layer.
    text_available: bool
    ai_status: CVAIStatus
    #: True when half a CV check was taken from this month's free quota.
    quota_charged: bool
    name: str
    email: str
    phone: str
    years_of_experience: float | None
    #: Fields HR should check (highlighted in the CRM).
    unsure_fields: list[CVDraftField]
    email_status: CVEmailStatus
    #: Every email / phone found, for HR to pick another (first = suggested).
    email_options: list[str]
    phone_options: list[str]
    duplicates: list[CVDuplicate]


class CVConfirmRequest(BaseModel):
    """``POST /applications/from-cv``: HR's reviewed values."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    job_id: int
    draft_token: str = Field(min_length=20, max_length=4096)
    name: str = Field(min_length=1, max_length=255)
    #: Optional: a CV without a working email can still be saved.
    email: EmailStr | None = Field(default=None, max_length=255)
    phone: str = Field(default="", max_length=32)
    years_of_experience: float | None = Field(default=None, ge=0, le=60)
    #: Email the candidate that HR started reviewing the CV (needs an email).
    notify_candidate: bool = True

    @field_validator("name")
    @classmethod
    def _single_line_name(cls, value: str) -> str:
        value = " ".join(_CONTROL_RE.sub(" ", value).split())
        if not value:
            raise ValueError("Name is required.")
        return value

    @field_validator("email", mode="before")
    @classmethod
    def _blank_email_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("phone")
    @classmethod
    def _phone_format(cls, value: str) -> str:
        value = " ".join(value.split())
        if value and not _PHONE_RE.match(value):
            raise ValueError("Enter a valid phone number.")
        return value
