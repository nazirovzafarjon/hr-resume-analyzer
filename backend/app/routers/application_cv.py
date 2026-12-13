"""HR CV upload under /api/applications, and the candidate's "review started" email.

POST   /api/applications/parse-cv      — HR uploads a CV: AI draft, nothing saved yet
POST   /api/applications/from-cv       — create the application from a confirmed CV draft
POST   /api/applications/{id}/notify-candidate — email the candidate
"""


import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import cast

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.rate_limit import SlidingWindowLimiter
from app.dependencies.audit import get_audit_context
from app.dependencies.auth import AccessScope, get_access_scope
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.application import SOURCE_HR_UPLOAD, Application
from app.routers.application_helpers import (
    _build_detail_response,
    _get_owned_application,
    _get_owned_job,
)
from app.schemas.application import (
    ApplicationDetailResponse,
)
from app.schemas.cv_upload import (
    CVAIStatus,
    CVConfirmRequest,
    CVDraftField,
    CVDraftResponse,
    CVDuplicate,
    CVEmailStatus,
)
from app.services import audit, cv_upload
from app.services import candidate_notifications as candidate_notification_service
from app.services.ai import cv_parser
from app.services.ai import monitoring as ai_monitoring
from app.services.ai.usage import AIUsage, measure_usage
from app.services.ai import provider as ai_provider_service
from app.services.ai.errors import AIServiceError
from app.services.audit import AuditAction, AuditContext, AuditResource
from app.services.resume_text import extract_resume_text

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# HR CV upload: draft, then confirm
# ---------------------------------------------------------------------------

#: CV uploads per HR user per minute (each may call the AI and stores a file).
CV_UPLOADS_PER_MINUTE = 20
_cv_upload_limiter = SlidingWindowLimiter(
    max_events=CV_UPLOADS_PER_MINUTE, window_seconds=60, name="cv-upload"
)


def reset_rate_limits() -> None:
    """Forget recorded CV uploads (used by the test suite)."""
    _cv_upload_limiter.reset()


def _check_cv_upload_pace(user_id: int) -> None:
    key = str(user_id)
    if not _cv_upload_limiter.check(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You are uploading CVs too quickly. Please wait a moment and try again.",
            headers={"Retry-After": str(max(1, math.ceil(_cv_upload_limiter.retry_after(key))))},
        )


def _owned_job_ref(db: Session, job_id: int, scope: AccessScope) -> tuple[int, int]:
    """``(job id, owner id)`` of a job in scope, else 404 (thread pool).

    Releases the connection: the upload is read and parsed without one.
    """
    job = _get_owned_job(db, job_id, scope)
    ref = (job.id, job.owner_id)
    release_connection(db)
    return ref


def _reserve_cv_read(db: Session, owner_id: int, job_id: int) -> tuple[dict, AIAnalysisRun | None]:
    """The owner's AI setup and a reserved quota run (thread pool).

    ``reserve_cv_parse`` commits before the AI call, so no lock or connection
    is held while the provider answers.
    """
    try:
        cfg = ai_provider_service.resolve_for_user(db, owner_id)
        reserved = ai_provider_service.reserve_cv_parse(db, owner_id, cfg, job_id=job_id)
    except BaseException:
        db.rollback()
        raise
    release_connection(db)
    return cfg, reserved


async def _read_cv_with_ai(
    db: Session, *, owner_id: int, job_id: int, text: str
) -> tuple[cv_parser.CVFacts | None, CVAIStatus, bool]:
    """Ask the AI for name and experience; never fails the upload.

    Returns ``(facts, ai_status, quota_charged)``. Without text, AI setup or
    quota, or when the provider fails, HR fills the fields by hand and nothing
    is charged. The job owner's provider and quota are used, as for analysis.
    Database work runs in the thread pool and no connection is held while the
    provider answers.
    """
    if not text.strip():
        return None, "no_text", False
    cfg: dict = {}
    reserved = None
    started = time.monotonic()
    usage = AIUsage()

    async def finish(error: BaseException | None = None) -> None:
        await run_in_threadpool(
            ai_monitoring.complete_run,
            db,
            reserved,
            kind=ai_monitoring.KIND_CV_PARSE,
            cfg=cfg,
            duration_ms=round((time.monotonic() - started) * 1000),
            owner_id=owner_id,
            job_id=job_id,
            error=error,
            usage=usage,
        )

    try:
        cfg, reserved = await run_in_threadpool(_reserve_cv_read, db, owner_id, job_id)
        with measure_usage() as usage:
            facts = await cv_parser.read_cv_facts(
                text, cfg=cfg, today=datetime.now(timezone.utc).date()
            )
    except ai_provider_service.AIConfigurationRequiredError:
        return None, "not_configured", False
    except ai_provider_service.AIMonthlyLimitError:
        return None, "limit_reached", False
    except AIServiceError as exc:
        await finish(exc)
        return None, "failed", False
    except Exception as exc:  # noqa: BLE001 -- HR can still fill the draft by hand
        logger.exception("CV upload: AI read failed unexpectedly: job_id=%s", job_id)
        await finish(exc)
        return None, "failed", False
    await finish()
    return facts, "completed", reserved is not None


def _find_duplicates(db: Session, *, owner_id: int, job_id: int, email: str) -> list:
    """``cv_upload.find_duplicates``, then release the connection (thread pool)."""
    duplicates = cv_upload.find_duplicates(db, owner_id=owner_id, job_id=job_id, email=email)
    release_connection(db)
    return duplicates


def _display_file_name(filename: str | None) -> str:
    name = Path((filename or "").replace("\\", "/")).name
    return "".join(ch for ch in name if ch.isprintable())[:255] or "CV"


@router.post("/parse-cv", response_model=CVDraftResponse)
async def parse_cv(
    job_id: int = Query(..., description="Job the CV is uploaded for"),
    file: UploadFile = File(..., description="The candidate's CV (PDF, DOC, DOCX or TXT, max 10 MB)"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> CVDraftResponse:
    """Read an uploaded CV into a draft for HR to review. Saves no application.

    Email and phone come from the CV text by pattern; the AI reads only the
    start of the CV for the name and years of experience (half a CV check on
    the free plan, charged only when the AI answered). The file is kept as a
    draft for an hour; ``POST /from-cv`` with the returned token saves it.

    This endpoint is ``async`` (it awaits the AI), so every database and file
    step runs in the thread pool, and no pooled connection is held while the
    PDF is read or the AI answers: 20 parallel uploads once exhausted the pool
    and froze the whole API (loadtest/).
    """
    user_id = scope.user.id  # loaded by the dependency; read before release
    job_ref_id, owner_id = await run_in_threadpool(_owned_job_ref, db, job_id, scope)
    _check_cv_upload_pace(user_id)
    content = await file.read(cv_upload.MAX_CV_SIZE_BYTES + 1)
    try:
        suffix = cv_upload.check_cv_file(file.filename or "", file.content_type or "", content)
    except cv_upload.CVUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    await run_in_threadpool(cv_upload.sweep_expired_drafts)
    stored_name = await run_in_threadpool(cv_upload.store_draft_file, content, suffix)
    try:
        # Parsing a 10 MB PDF is CPU work: keep it off the event loop.
        extracted = await run_in_threadpool(
            extract_resume_text, cv_upload.draft_relative_path(stored_name)
        )
        text = extracted.text if extracted.available else ""
        emails = cv_upload.find_emails(text)
        phones = cv_upload.find_phones(text)
        facts, ai_status, charged = await _read_cv_with_ai(
            db, owner_id=owner_id, job_id=job_ref_id, text=text
        )

        email = emails[0] if emails else ""
        email_status = (
            await run_in_threadpool(cv_upload.check_email_domain, email)
            if email
            else cv_upload.EMAIL_MISSING
        )
        duplicates = await run_in_threadpool(
            _find_duplicates, db, owner_id=owner_id, job_id=job_ref_id, email=email
        )
        token, expires_at = cv_upload.issue_draft_token(
            user_id=user_id, job_id=job_ref_id, file_name=stored_name
        )
    except BaseException:
        # Synchronous on purpose: an awaited call would not run when the
        # request is being cancelled (client gone), leaving the draft behind.
        cv_upload.discard_draft_file(stored_name)
        raise

    unsure: list[CVDraftField] = []
    if facts is None or not facts.full_name or not facts.full_name_confident:
        unsure.append("name")
    if len(emails) != 1 or email_status not in (cv_upload.EMAIL_OK, cv_upload.EMAIL_UNKNOWN):
        unsure.append("email")
    if len(phones) != 1:
        unsure.append("phone")
    if facts is None or facts.years_of_experience is None or not facts.years_confident:
        unsure.append("years_of_experience")

    return CVDraftResponse(
        draft_token=token,
        expires_at=expires_at,
        job_id=job_ref_id,
        file_name=_display_file_name(file.filename),
        text_available=bool(text),
        ai_status=ai_status,
        quota_charged=charged,
        name=facts.full_name if facts else "",
        email=email,
        phone=phones[0] if phones else "",
        years_of_experience=facts.years_of_experience if facts else None,
        unsure_fields=unsure,
        email_status=cast(CVEmailStatus, email_status),
        email_options=emails[:5],
        phone_options=phones[:5],
        duplicates=[CVDuplicate(**vars(item)) for item in duplicates],
    )


@router.post(
    "/from-cv", response_model=ApplicationDetailResponse, status_code=status.HTTP_201_CREATED
)
def create_application_from_cv(
    payload: CVConfirmRequest,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> ApplicationDetailResponse:
    """Save a reviewed CV draft as an application (``source = hr_upload``).

    The token must come from this user's upload for this job, within the
    hour, and works once. With ``notify_candidate`` (default) and an email,
    the candidate gets the "review started" email (see
    ``services.candidate_notifications``). The application is not analysed
    automatically (a full check is HR's separate click).
    """
    job = _get_owned_job(db, payload.job_id, scope)
    try:
        application = cv_upload.confirm_draft(
            db,
            job=job,
            user_id=scope.user.id,
            token=payload.draft_token,
            fields=cv_upload.ConfirmedFields(
                name=payload.name,
                email=str(payload.email) if payload.email else "",
                phone=payload.phone,
                years_of_experience=payload.years_of_experience,
            ),
        )
    except cv_upload.CVUploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    audit.record(
        db,
        AuditAction.CREATE_APPLICATION,
        resource_type=AuditResource.APPLICATION,
        resource_id=application.id,
        actor=scope.user,
        details={"job_id": job.id, "source": application.source},
        context=audit_ctx,
    )
    if payload.notify_candidate:
        _notify_candidate(db, application, owner_id=job.owner_id)
    return _build_detail_response(application)


def _notify_candidate(db: Session, application: Application, *, owner_id: int) -> None:
    address = candidate_notification_service.normalize_email(application.email)
    if not address:
        return
    # DNS first, outside the transaction that holds the per-HR lock.
    domain_status = cv_upload.check_email_domain(address)
    result = candidate_notification_service.queue_review_started(
        db, application, owner_id=owner_id, domain_status=domain_status
    )
    candidate_notification_service.publish(db, result)
    db.refresh(application)


@router.post("/{application_id}/notify-candidate", response_model=ApplicationDetailResponse)
def notify_candidate(
    application_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationDetailResponse:
    """Send the "review started" email for an HR upload not notified yet.

    For an upload saved without notifying, or whose email failed or was
    skipped (e.g. the daily limit). An email already sent, refused by the
    candidate or bounced is never sent again (409).
    """
    application = _get_owned_application(db, application_id, scope)
    if application.source != SOURCE_HR_UPLOAD:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only applications HR uploaded can be notified this way.",
        )
    if not candidate_notification_service.normalize_email(application.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="The application has no email address."
        )
    if not candidate_notification_service.can_notify(application):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The candidate was already notified or does not want these emails.",
        )
    _notify_candidate(db, application, owner_id=application.job.owner_id)
    return _build_detail_response(application)
