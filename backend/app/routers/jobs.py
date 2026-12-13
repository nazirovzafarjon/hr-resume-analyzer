"""Job CRUD API endpoints.

An HR user manages their own jobs; an admin session manages every HR user's
jobs through the same endpoints (see ``dependencies.auth.AccessScope``).
Another user's job looks exactly like a missing one (404) to a regular HR user.
"""

import logging
import math
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.rate_limit import SlidingWindowLimiter
from app.crud import job as job_crud
from app.crud import job_draft as job_draft_crud
from app.crud import application_form as application_form_crud
from app.dependencies.audit import get_audit_context
from app.dependencies.auth import AccessScope, get_access_scope
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.application_form import ApplicationForm
from app.models.job import Job
from app.schemas.application_form import (
    ApplicationFormPublishRequest,
    ApplicationFormResponse,
    ApplicationFormPayload,
    FormValidationError,
)
from app.schemas.job import (
    JobAIAnalysisResult,
    JobAnalyzeRequest,
    JobCreate,
    JobResponse,
    JobUpdate,
    RequirementFileText,
)
from app.services.ai import monitoring as ai_monitoring
from app.services.ai.usage import AIUsage, measure_usage
from app.services.ai import provider as ai_provider_service
from app.services import application_form as application_form_service
from app.services import audit
from app.services import notifications
from app.services import requirement_file
from app.services.audit import AuditAction, AuditContext, AuditResource
from app.services.ai.errors import AIServiceError, AIRateLimitError
from app.services.ai.job_analyzer import analyze_vacancy


logger = logging.getLogger(__name__)

router = APIRouter()

#: Requirement files read per HR user per minute (each may run OCR).
REQUIREMENT_FILES_PER_MINUTE = 10
_requirement_file_limiter = SlidingWindowLimiter(
    max_events=REQUIREMENT_FILES_PER_MINUTE, window_seconds=60, name="job-requirement-file"
)


def reset_rate_limits() -> None:
    """Forget recorded uploads (used by the test suite)."""
    _requirement_file_limiter.reset()


def _get_owned_job(db: Session, job_id: int, scope: AccessScope) -> Job:
    """Return the job if it is in the caller's scope, else raise 404."""
    job = job_crud.get_job(db, job_id)
    if job is None or not scope.can_access(job.owner_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


def _get_owned_application_form(db: Session, job_id: int, scope: AccessScope):
    """Return the job's application form (owner or admin) or raise 404."""
    job = _get_owned_job(db, job_id, scope)
    form = application_form_crud.get_form_by_job(db, job.id)
    if form is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No application form configured for this job yet.",
        )
    return job, form


@router.get("", response_model=list[JobResponse])
def list_jobs(
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> list[Job]:
    """Return the caller's jobs (every HR user's jobs in an admin session)."""
    return job_crud.get_jobs_for_user(db, scope.owner_id)


@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
def create_job(
    payload: JobCreate,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> Job:
    """Create a new job owned by the caller (an admin creates it as their own).

    When ``payload.application_form`` is provided (the "Generate Public
    Application Link" step of the create flow), the reviewed fields are
    validated, stored and a public token is generated atomically with the
    job. Invalid form data fails the whole request (HTTP 422) so no job is
    created without its reviewed form.

    ``payload.draft_id`` names the caller's draft the job was finished from;
    it is deleted only after the job (and its form) were stored, so a failed
    create keeps the draft.
    """
    job = job_crud.create_job(db, scope.user.id, payload)
    if payload.application_form is not None:
        try:
            application_form_service.create_form_for_job(
                db,
                job,
                payload.application_form.model_dump()["fields"],
                payload.application_form.language,
            )
        except FormValidationError as exc:
            # ``create_job`` already committed, so remove the job again to
            # keep job + form creation atomic: a failed publish must not
            # leave a job without its reviewed form behind.
            job_crud.delete_job(db, job.id)
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message
            ) from exc
    if payload.draft_id is not None:
        draft = job_draft_crud.get_owned_draft(db, payload.draft_id, scope.user.id)
        if draft is not None:
            job_draft_crud.delete_draft(db, draft)
    db.refresh(job)
    audit.record(
        db,
        AuditAction.CREATE_JOB,
        resource_type=AuditResource.JOB,
        resource_id=job.id,
        actor=scope.user,
        details={"position": job.position, "company": job.company_name},
        context=audit_ctx,
    )
    return job


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> Job:
    """Return a single job in the caller's scope."""
    return _get_owned_job(db, job_id, scope)


@router.put("/{job_id}", response_model=JobResponse)
def update_job(
    job_id: int,
    payload: JobUpdate,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> Job:
    """Update a job in the caller's scope."""
    job = _get_owned_job(db, job_id, scope)
    job = job_crud.update_job(db, job, payload)
    audit.record(
        db,
        AuditAction.UPDATE_JOB,
        resource_type=AuditResource.JOB,
        resource_id=job.id,
        actor=scope.user,
        details={"fields": audit.changed_fields(payload)},
        context=audit_ctx,
    )
    return job


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(
    job_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> None:
    """Delete a job in the caller's scope."""
    job = _get_owned_job(db, job_id, scope)
    details = {"position": job.position, "company": job.company_name}
    owner_id = job.owner_id
    snapshot = notifications.snapshot_job(job)
    job_crud.delete_job(db, job_id)
    audit.record(
        db,
        AuditAction.DELETE_JOB,
        resource_type=AuditResource.JOB,
        resource_id=job_id,
        actor=scope.user,
        details=details,
        context=audit_ctx,
    )
    notifications.notify_job_deleted(db, owner_id=owner_id, actor=scope.user, job_data=snapshot)
    return None


# ---------------------------------------------------------------------------
# Application form configuration (public application link management)
# ---------------------------------------------------------------------------


@router.get("/{job_id}/application-form", response_model=ApplicationFormResponse)
def get_application_form(
    job_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationForm:
    """Return the job's application form configuration (owner or admin)."""
    _job, form = _get_owned_application_form(db, job_id, scope)
    return form


@router.put("/{job_id}/application-form", response_model=ApplicationFormResponse)
def save_application_form(
    job_id: int,
    payload: ApplicationFormPayload,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationForm:
    """Create or update the job's application form configuration.

    Updating the fields never rotates the public token, so existing shared
    links keep working — HR's customised form is preserved unless the token
    is explicitly regenerated via the publish endpoint.
    """
    job = _get_owned_job(db, job_id, scope)
    try:
        form = application_form_service.upsert_form_for_job(
            db, job, payload.fields, payload.language
        )
    except FormValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message
        ) from exc
    return form


@router.post(
    "/{job_id}/application-form/publish", response_model=ApplicationFormResponse
)
def publish_application_form(
    job_id: int,
    payload: ApplicationFormPublishRequest | None = None,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationForm:
    """(Re)generate the public token for the job's application form.

    With ``regenerate_token`` the old link stops working (used when a link
    was shared too widely); without it the existing token is returned as-is.
    """
    _job, form = _get_owned_application_form(db, job_id, scope)
    regenerate = bool(payload.regenerate_token) if payload is not None else False
    return application_form_service.publish_form(
        db, form, regenerate_token=regenerate
    )


@router.delete("/{job_id}/application-form", status_code=status.HTTP_204_NO_CONTENT)
def reset_application_form(
    job_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> None:
    """Remove the job's application form configuration (explicit reset).

    Existing candidates and their stored answers are preserved; only the
    form configuration and its public link are removed.
    """
    _job, form = _get_owned_application_form(db, job_id, scope)
    application_form_crud.delete_form(db, form)
    return None


def _shown_file_name(filename: str | None) -> str:
    name = Path((filename or "").replace("\\", "/")).name
    return "".join(ch for ch in name if ch.isprintable())[:255] or "file"


@router.post(
    "/requirement-file",
    response_model=RequirementFileText,
    responses={
        413: {"description": "Over 10 MB, or an image over 40 megapixels"},
        415: {"description": "Not PDF, DOCX, TXT, PNG, JPG or WEBP (or the bytes do not match)"},
        422: {"description": "No text found, damaged, password-protected or too slow to read"},
        429: {"description": "Too many files in a minute"},
        503: {"description": "All readers busy (Retry-After), or OCR not installed"},
    },
)
async def read_requirement_file(
    file: UploadFile = File(..., description="PDF, DOCX, TXT, PNG, JPG or WEBP, max 10 MB"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
):
    """Return the text of a vacancy's requirement file. Stores nothing.

    Scans and images are read by OCR. Errors carry a ``code`` next to
    ``detail`` (``empty``, ``too_large``, ``legacy_doc``, ``unsupported``,
    ``mismatch``, ``image_too_large``, ``no_text``, ``unreadable``,
    ``encrypted``, ``timeout``, ``busy``, ``ocr_unavailable``).

    The sign-in check left a pooled connection checked out; it is released
    before the (up to many seconds of) reading and OCR.
    """
    user_id = scope.user.id
    await run_in_threadpool(release_connection, db)
    key = str(user_id)
    if not _requirement_file_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You are uploading files too quickly. Please wait a moment and try again.",
            headers={
                "Retry-After": str(max(1, math.ceil(_requirement_file_limiter.retry_after(key))))
            },
        )
    content = await file.read(requirement_file.MAX_FILE_BYTES + 1)
    started = time.monotonic()
    try:
        result = await run_in_threadpool(
            requirement_file.extract, file.filename or "", file.content_type or "", content
        )
    except requirement_file.RequirementFileError as exc:
        logger.info(
            "Requirement file refused: code=%s size=%s user_id=%s", exc.code, len(content), user_id
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
            headers={"Retry-After": "5"} if exc.code == "busy" else None,
        )
    logger.info(
        "Requirement file read: kind=%s ocr=%s pages=%s chars=%s ms=%s user_id=%s",
        result.kind,
        result.ocr,
        result.pages_read,
        len(result.text),
        round((time.monotonic() - started) * 1000),
        user_id,
    )
    return RequirementFileText(
        text=result.text,
        file_name=_shown_file_name(file.filename),
        kind=result.kind,
        ocr=result.ocr,
        pages=result.pages,
        pages_read=result.pages_read,
        truncated=result.truncated,
    )


@router.post("/analyze", response_model=JobAIAnalysisResult)
async def analyze_job(
    payload: JobAnalyzeRequest,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> JobAIAnalysisResult:
    """Analyze a vacancy using AI and return structured job information.

    The AI extracts company name, position, description, required skills,
    and required experience from the provided vacancy text.

    This endpoint does not create a job - it only returns the AI analysis
    for the user to review and optionally use when creating a job.

    Database work runs in the thread pool and no pooled connection is held
    while the provider answers (see ``release_connection``).
    """
    user_id = scope.user.id  # loaded by the dependency; read before release
    cfg: dict = {}
    reserved_run = None
    started = time.monotonic()
    usage = AIUsage()

    async def record(error: BaseException | None = None) -> None:
        await run_in_threadpool(
            ai_monitoring.complete_run,
            db,
            reserved_run,
            kind=ai_monitoring.KIND_VACANCY,
            cfg=cfg,
            duration_ms=round((time.monotonic() - started) * 1000),
            owner_id=user_id,
            error=error,
            usage=usage,
        )

    try:
        # The user's own provider when configured, else the platform's.
        cfg, reserved_run = await run_in_threadpool(_reserve_job_analysis, db, user_id)
        with measure_usage() as usage:
            result = await analyze_vacancy(
                payload.content, cfg=cfg, form_language=payload.form_language
            )
    except AIServiceError as exc:
        # Neither a rejected vacancy text (422), missing AI configuration, nor
        # hitting the monthly quota reached a provider, so release any slot and
        # do not log it as a provider attempt.
        if exc.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY or isinstance(
            exc,
            (
                ai_provider_service.AIConfigurationRequiredError,
                ai_provider_service.AIMonthlyLimitError,
            ),
        ):
            await run_in_threadpool(ai_monitoring.discard_run, db, reserved_run)
        else:
            await record(exc)
        exc = ai_provider_service.safe_error_for(cfg, exc)
        headers = None
        if isinstance(exc, AIRateLimitError) and exc.retry_after:
            headers = {"Retry-After": str(math.ceil(exc.retry_after))}
        raise HTTPException(status_code=exc.status_code, detail=exc.message, headers=headers)
    except Exception as exc:
        if reserved_run is not None:
            await record(exc)
        raise
    await record()
    return result


def _reserve_job_analysis(db: Session, user_id: int) -> tuple[dict, AIAnalysisRun | None]:
    """The user's AI setup and a reserved quota slot (thread pool).

    ``reserve_job_analysis`` commits before the AI call; the connection is
    released so the provider's answer is awaited without one.
    """
    try:
        cfg = ai_provider_service.resolve_for_user(db, user_id)
        reserved = ai_provider_service.reserve_job_analysis(db, user_id, cfg)
    except BaseException:
        db.rollback()
        raise
    release_connection(db)
    return cfg, reserved
