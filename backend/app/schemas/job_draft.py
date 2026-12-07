"""Pydantic schemas for job drafts (the saved, unfinished create-job flow).

A draft stores what HR had typed so far, so it is deliberately lenient about
*content* (an empty position or a question without a label is fine while
the job is unfinished) and strict about *shape and size*: unknown keys are
rejected and every string and list is bounded, so a draft can never be used
to park arbitrary or oversized data on the server. The real validation runs
when the draft finally becomes a job through ``POST /jobs``.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.application_form import (
    MAX_DESCRIPTION_LENGTH,
    MAX_FIELDS,
    MAX_LABEL_LENGTH,
    MAX_OPTION_LENGTH,
    MAX_OPTIONS_PER_FIELD,
    FieldType,
    FormLanguage,
)

#: One HR user keeps at most this many drafts; saving one more is refused
#: (HTTP 409) until an old one is finished or deleted.
MAX_DRAFTS_PER_USER = 20

MAX_SHORT_TEXT = 255
MAX_JOB_DESCRIPTION = 20_000
#: Same ceiling as the text the AI analysis accepts (``JobAnalyzeRequest``).
MAX_REQUIREMENT_FILE_TEXT = 50_000
MAX_AI_INSTRUCTIONS = 5_000
MAX_SKILLS = 100
MAX_SKILL_LENGTH = 100
#: The requirement file is read in the browser; only its name, size and text
#: are kept. 10 MB is far above any real ``.txt`` vacancy.
MAX_REQUIREMENT_FILE_SIZE = 10 * 1024 * 1024

DraftStep = Literal["input", "review"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JobDraftReview(_Strict):
    """The reviewed job information of the second step."""

    company_name: str = Field(default="", max_length=MAX_SHORT_TEXT)
    position: str = Field(default="", max_length=MAX_SHORT_TEXT)
    description: str = Field(default="", max_length=MAX_JOB_DESCRIPTION)
    required_skills: str = Field(default="", max_length=MAX_SKILLS * (MAX_SKILL_LENGTH + 2))
    required_experience: str = Field(default="", max_length=MAX_SHORT_TEXT)
    #: True when HR skipped the AI analysis ("Continue without AI").
    manual_entry: bool = False


class JobDraftField(_Strict):
    """An application-form question while it is still being edited.

    Same keys and limits as ``ApplicationFieldDefinition`` but without its
    content rules (a label may still be empty, a select may still have no
    options): ``POST /jobs`` applies those when the job is created.
    """

    id: str = Field(min_length=1, max_length=64)
    key: str = Field(default="", max_length=64)
    label: str = Field(default="", max_length=MAX_LABEL_LENGTH)
    type: FieldType
    required: bool = False
    description: str = Field(default="", max_length=MAX_DESCRIPTION_LENGTH)
    options: list[str] = Field(default_factory=list, max_length=MAX_OPTIONS_PER_FIELD)
    order: int = Field(default=0, ge=0, le=10_000)

    @model_validator(mode="after")
    def _bound_options(self) -> "JobDraftField":
        if any(len(option) > MAX_OPTION_LENGTH for option in self.options):
            raise ValueError(f"An option is longer than {MAX_OPTION_LENGTH} characters.")
        return self


class JobDraftData(_Strict):
    """Everything the create-job flow needs to resume where HR left off."""

    step: DraftStep = "input"
    form_language: FormLanguage | None = None

    # Step 1: job information as typed.
    company_name: str = Field(default="", max_length=MAX_SHORT_TEXT)
    position: str = Field(default="", max_length=MAX_SHORT_TEXT)
    description: str = Field(default="", max_length=MAX_JOB_DESCRIPTION)
    required_experience: str = Field(default="", max_length=MAX_SHORT_TEXT)
    required_skills: list[str] = Field(default_factory=list, max_length=MAX_SKILLS)
    ai_instructions: str = Field(default="", max_length=MAX_AI_INSTRUCTIONS)
    requirement_file_name: str | None = Field(default=None, max_length=MAX_SHORT_TEXT)
    requirement_file_size: int | None = Field(default=None, ge=0, le=MAX_REQUIREMENT_FILE_SIZE)
    requirement_file_text: str = Field(default="", max_length=MAX_REQUIREMENT_FILE_TEXT)

    # Step 2: reviewed job information and the application form.
    review: JobDraftReview | None = None
    form_fields: list[JobDraftField] = Field(default_factory=list, max_length=MAX_FIELDS)

    @model_validator(mode="after")
    def _check_consistency(self) -> "JobDraftData":
        if any(len(skill) > MAX_SKILL_LENGTH for skill in self.required_skills):
            raise ValueError(f"A skill is longer than {MAX_SKILL_LENGTH} characters.")
        if self.step == "review" and self.review is None:
            raise ValueError("A draft on the review step needs the reviewed job information.")
        if not self._has_content():
            raise ValueError("The draft is empty: there is nothing to save yet.")
        return self

    def _has_content(self) -> bool:
        texts = (
            self.company_name,
            self.position,
            self.description,
            self.required_experience,
            self.ai_instructions,
            self.requirement_file_text,
        )
        return (
            any(text.strip() for text in texts)
            or bool(self.required_skills)
            or self.review is not None
        )


class JobDraftSummary(BaseModel):
    """One row of the drafts list on the Jobs page."""

    id: int
    company_name: str
    position: str
    step: DraftStep
    created_at: datetime
    updated_at: datetime


class JobDraftResponse(JobDraftSummary):
    """A draft with everything needed to resume the create-job flow."""

    data: JobDraftData
