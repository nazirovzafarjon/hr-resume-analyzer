"""Public API endpoints (no authentication required): candidate applications
and the landing page's Contact Us form."""

import json
import math
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.core.database import get_db, release_connection
from app.core.rate_limit import SlidingWindowLimiter, hashed_key
from app.crud import job as job_crud
from app.crud import application_form as application_form_crud
from app.dependencies.candidate_auth import get_optional_candidate
from app.models.candidate_account import CandidateAccount
from app.models.job import Job
from app.schemas.application_form import (
    MAX_FIELDS,
    PublicApplicationResponse,
    PublicSubmissionResult,
)
from app.schemas.contact_message import ContactMessageCreate, ContactMessageResult
from app.schemas.job import PublicJobSummary
from app.services import application_form as application_form_service
from app.services import audit
from app.services import contact_message as contact_message_service

router = APIRouter(prefix="/public", tags=["public"])

# Candidate-safe messages (never expose internal errors publicly).
_LINK_UNAVAILABLE = "This application link is no longer available."

#: Submission attempts one client address may make within the window. Apply
#: links are public and the duplicate check is per email, so without this a
#: script could fill the disk with 10 MB CVs and flood the HR owner with
#: new-application notifications. Generous enough for a shared office or
#: campus network applying to a few jobs.
PUBLIC_SUBMITS_PER_CLIENT = 10
PUBLIC_SUBMIT_WINDOW_SECONDS = 10 * 60
_TOO_MANY_SUBMISSIONS = "Too many applications from your network. Please try again later."

_submit_limiter = SlidingWindowLimiter(
    max_events=PUBLIC_SUBMITS_PER_CLIENT,
    window_seconds=PUBLIC_SUBMIT_WINDOW_SECONDS,
    name="public-apply",
)


def _check_submit_pace(request: Request) -> None:
    """Count this submission attempt for the client; 429 once over the limit.

    Runs before the multipart body is parsed, so a flood costs no file reads.
    The address is hashed: the Redis key never holds a raw IP.
    """
    key = hashed_key(request.client.host if request.client else "unknown")
    if not _submit_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=_TOO_MANY_SUBMISSIONS,
            headers={"Retry-After": str(max(1, math.ceil(_submit_limiter.retry_after(key))))},
        )


@router.get(
    "/jobs/{job_id}",
    response_model=PublicJobSummary,
)
def public_get_job(
    job_id: str,
    db: Session = Depends(get_db),
) -> PublicJobSummary:
    """Get job presentation fields for a public application page (no auth).

    Legacy lookup (superseded by the token-based ``/public/applications/{token}``
    flow). Returns only presentation fields — never ``leads_count`` or the
    application form (which carries its secret ``public_token``): this
    endpoint accepts a guessable integer id, so nothing sensitive can ride
    along with it.
    """
    job: Job | None = None
    try:
        job_uuid = uuid.UUID(job_id)
        job = job_crud.get_job_by_public_id(db, job_uuid)
    except ValueError:
        try:
            job = job_crud.get_job(db, int(job_id))
        except ValueError:
            pass

    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    return job


def _audit_received(db: Session, application_id: int, job: Job) -> None:
    """Audit an incoming public application.

    There is no actor (the applicant has no account) and deliberately no IP /
    user agent: the applicant is a private person, not a platform user.
    """
    audit.record(
        db,
        audit.AuditAction.APPLICATION_RECEIVED,
        resource_type=audit.AuditResource.APPLICATION,
        resource_id=application_id,
        details={"job_id": job.id, "owner_id": job.owner_id},
    )


# ---------------------------------------------------------------------------
# Public application-form endpoints (fixed template, token-based)
# ---------------------------------------------------------------------------


def _get_form_with_job(db: Session, token: str):
    """Resolve a public token to its application form + job, or 404."""
    form = application_form_crud.get_form_by_token(db, token)
    if form is None or form.job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_LINK_UNAVAILABLE
        )
    return form, form.job


@router.get(
    "/applications/{token}",
    response_model=PublicApplicationResponse,
)
def public_get_application(token: str, db: Session = Depends(get_db)):
    """Return the public application page data (no auth).

    Serves only the job presentation fields and the reviewed application
    field configuration — never owner information, internal ids, analytics
    or AI configuration.
    """
    form, job = _get_form_with_job(db, token)
    return application_form_service.build_public_payload(job, form)


@router.post(
    "/applications/{token}/submit",
    response_model=PublicSubmissionResult,
    status_code=status.HTTP_201_CREATED,
)
async def public_submit_application(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
    candidate: CandidateAccount | None = Depends(get_optional_candidate),
):
    """Accept a candidate submission for a published application form.

    Multipart/form-data with:
    - ``values``: JSON string mapping field id -> submitted value
    - one file part per ``file`` field, keyed by the field's id

    The payload is fully validated server-side against the stored field
    configuration before anything is persisted. No authentication — the
    token is the credential. A signed-in Candidate Portal account (optional
    ``candidate_access`` bearer token) gets the application linked to it, so
    it shows up in their portal; guests can still apply.

    Too many attempts from one client get 429 with ``Retry-After``. Every
    database step runs in the thread pool, and no connection is held while
    the (possibly slow) upload arrives: see ``release_connection``.
    """
    candidate_account_id = candidate.id if candidate else None
    file_field_ids = await run_in_threadpool(_open_form_file_fields, db, token)
    _check_submit_pace(request)

    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" not in content_type:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid submission format.",
        )

    # Starlette's defaults allow 1000 parts of each kind; a form never has
    # more than MAX_FIELDS fields. Too many parts -> 400 before reading them.
    async with request.form(max_files=MAX_FIELDS, max_fields=MAX_FIELDS + 1) as form_data:
        raw_values = form_data.get("values")
        if not isinstance(raw_values, str):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid application data.",
            )
        try:
            values = json.loads(raw_values)
        except (ValueError, TypeError):
            raise HTTPException(  # noqa: B904, TRY200 — candidate-safe message
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Invalid application data.",
            ) from None

        # Read only the form's own file fields (first part wins); anything
        # else in the body is never loaded into memory.
        files: dict[str, tuple[str, str, bytes]] = {}
        for key, part in form_data.multi_items():
            if not isinstance(part, StarletteUploadFile):
                continue
            if key in files or key not in file_field_ids:
                continue
            content = await part.read()
            files[key] = (part.filename or "", part.content_type or "", content)

    await run_in_threadpool(_store_submission, db, token, values, files, candidate_account_id)
    return PublicSubmissionResult()


def _open_form_file_fields(db: Session, token: str) -> set[str]:
    """404 unless the link is live; the ids of its file fields.

    Releases the connection before the endpoint reads the upload.
    """
    form, _job = _get_form_with_job(db, token)
    file_ids = {
        field["id"]
        for field in (form.fields or [])
        if field.get("type") == "file" and isinstance(field.get("id"), str)
    }
    release_connection(db)
    return file_ids


def _store_submission(
    db: Session,
    token: str,
    values: object,
    files: dict[str, tuple[str, str, bytes]],
    candidate_account_id: int | None,
) -> None:
    """Validate and save the submission (thread pool).

    The form is read again: the link may have been switched off while the
    upload was arriving, and then nothing is saved (404).
    """
    form, job = _get_form_with_job(db, token)
    try:
        application_id = application_form_service.submit_public_application(
            db, job, form, values, files, candidate_account_id=candidate_account_id
        )
    except application_form_service.SubmissionValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message
        ) from exc
    except application_form_service.DuplicateSubmissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=exc.message
        ) from exc

    _audit_received(db, application_id, job)


# ---------------------------------------------------------------------------
# Contact Us (landing page)
# ---------------------------------------------------------------------------


@router.post(
    "/contact",
    response_model=ContactMessageResult,
    status_code=status.HTTP_201_CREATED,
)
def public_contact(
    payload: ContactMessageCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> ContactMessageResult:
    """Store a Contact Us message from the landing page (no auth).

    The body is validated by :class:`ContactMessageCreate` (required, trimmed
    names and message, a real email address); invalid input gets the usual
    422 and is never stored. Signed-in visitors use the same endpoint — no
    token is read. Database failures surface as the app-wide 503 and are
    logged server-side, never echoed to the visitor.
    """
    client_key = request.client.host if request.client else "unknown"
    try:
        contact_message_service.submit_contact_message(db, payload, client_key)
    except contact_message_service.ContactRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=exc.message
        ) from exc
    return ContactMessageResult()
