"""Job draft API endpoints (``/api/job-drafts``).

HR saves an unfinished create-job flow here when leaving it ("Save as
draft") and resumes it later from the Jobs page. Drafts are personal: every
session, an admin session included, sees only the drafts its own user saved,
and another user's draft answers exactly like a missing one (404).

Saving is cheap but stored, so it is bounded twice: by count
(``MAX_DRAFTS_PER_USER``) and by pace (``SAVES_PER_MINUTE`` per user, 429
with ``Retry-After`` beyond it). A person saves a draft a few times a
minute at most; a script hammering the endpoint is stopped.
"""

import math

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import SlidingWindowLimiter
from app.crud import job_draft as draft_crud
from app.dependencies.auth import AccessScope, get_access_scope
from app.models.job_draft import JobDraft
from app.schemas.job_draft import (
    MAX_DRAFTS_PER_USER,
    MAX_SHORT_TEXT,
    JobDraftData,
    JobDraftResponse,
    JobDraftSummary,
)

router = APIRouter()

SAVES_PER_MINUTE = 30
_save_limiter = SlidingWindowLimiter(max_events=SAVES_PER_MINUTE, window_seconds=60, name="job-draft-save")


def reset_rate_limits() -> None:
    """Forget recorded saves (used by the test suite)."""
    _save_limiter.reset()


def _check_save_pace(scope: AccessScope) -> None:
    key = str(scope.user.id)
    if not _save_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You are saving drafts too quickly. Please wait a moment and try again.",
            headers={"Retry-After": str(max(1, math.ceil(_save_limiter.retry_after(key))))},
        )


def _text(source: dict[str, Any], key: str) -> str:
    value = source.get(key)
    return value.strip()[:MAX_SHORT_TEXT] if isinstance(value, str) else ""


def _to_summary(draft: JobDraft) -> JobDraftSummary:
    """The list row, read leniently from the stored JSON.

    Never validated here on purpose: a draft stored under an older shape must
    not turn the whole Jobs page into a 500. It still lists, so HR can delete it.
    """
    data = draft.data if isinstance(draft.data, dict) else {}
    on_review = data.get("step") == "review"
    review = data.get("review")
    source = review if on_review and isinstance(review, dict) else data
    return JobDraftSummary(
        id=draft.id,
        company_name=_text(source, "company_name"),
        position=_text(source, "position"),
        step="review" if on_review else "input",
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


def _to_response(draft: JobDraft) -> JobDraftResponse:
    """The full draft; one that no longer matches the schema is a clean 409."""
    try:
        data = JobDraftData.model_validate(draft.data)
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This draft can no longer be opened. Delete it on the Jobs page "
                "and start the job again."
            ),
        ) from exc
    return JobDraftResponse(**_to_summary(draft).model_dump(), data=data)


def _get_owned(db: Session, draft_id: int, scope: AccessScope) -> JobDraft:
    draft = draft_crud.get_owned_draft(db, draft_id, scope.user.id)
    if draft is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft not found")
    return draft


@router.get("", response_model=list[JobDraftSummary])
def list_drafts(
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> list[JobDraftSummary]:
    """Return the caller's own drafts, most recently saved first."""
    return [_to_summary(draft) for draft in draft_crud.list_drafts(db, scope.user.id)]


@router.post("", response_model=JobDraftResponse, status_code=status.HTTP_201_CREATED)
def create_draft(
    payload: JobDraftData,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> JobDraftResponse:
    """Save a new draft. Refused (409) once the caller keeps the maximum."""
    _check_save_pace(scope)
    if draft_crud.count_drafts(db, scope.user.id) >= MAX_DRAFTS_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"You already have {MAX_DRAFTS_PER_USER} job drafts. Finish or delete "
                "one of them on the Jobs page to save a new one."
            ),
        )
    draft = draft_crud.create_draft(db, scope.user.id, payload.model_dump(mode="json"))
    return _to_response(draft)


@router.get("/{draft_id}", response_model=JobDraftResponse)
def get_draft(
    draft_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> JobDraftResponse:
    """Return one of the caller's drafts with everything needed to resume it."""
    return _to_response(_get_owned(db, draft_id, scope))


@router.put("/{draft_id}", response_model=JobDraftResponse)
def update_draft(
    draft_id: int,
    payload: JobDraftData,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> JobDraftResponse:
    """Replace the saved state of one of the caller's drafts."""
    _check_save_pace(scope)
    draft = _get_owned(db, draft_id, scope)
    draft = draft_crud.update_draft(db, draft, payload.model_dump(mode="json"))
    return _to_response(draft)


@router.delete("/{draft_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_draft(
    draft_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> None:
    """Delete one of the caller's drafts."""
    draft_crud.delete_draft(db, _get_owned(db, draft_id, scope))
