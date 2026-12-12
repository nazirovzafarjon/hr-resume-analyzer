"""Application/candidate API endpoints (the Applications menu's backend).

Every endpoint here works on ``applications`` rows; a "candidate" is an
application HR moved into the hiring pipeline (``candidate_at`` set).

Endpoints
---------
Access: an HR user works on applications of their own jobs; an admin session
works on every HR user's applications with the same actions (see
``dependencies.auth.AccessScope``). Out-of-scope rows behave like missing ones.

GET    /api/applications               — list applications (in the caller's scope)
POST   /api/applications               — create an application manually
POST   /api/applications/parse-cv      — HR uploads a CV: AI draft, nothing saved yet
POST   /api/applications/from-cv       — create the application from a confirmed CV draft
GET    /api/applications/{id}          — get full application detail
PATCH  /api/applications/{id}          — update HR-owned fields
DELETE /api/applications/{id}          — delete application
POST   /api/applications/{id}/analyze  — run AI analysis (reads resume from disk)
GET    /api/applications/{id}/analysis — read stored AI analysis (never calls AI)
POST   /api/applications/{id}/convert-to-candidate — move to candidate pipeline
GET    /api/applications/{id}/resume   — view (inline) or download the stored CV
"""

import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.rate_limit import SlidingWindowLimiter
from app.crud import batch as batch_crud
from app.crud import job as job_crud
from app.crud import application as application_crud
from app.dependencies.audit import get_audit_context
from app.dependencies.auth import AccessScope, get_access_scope
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.job import Job
from app.models.application import SOURCE_HR_UPLOAD, HiringStatus, InterviewStatus, Application
from app.schemas.application_analysis import ApplicationAnalysisResponse
from app.schemas.application import (
    AutoAnalyzeAvailableResponse,
    AutoAnalyzeProgressResponse,
    AutoAnalyzeStartRequest,
    AutoAnalyzeStartResponse,
    ApplicationDetailResponse,
    ApplicationItemResponse,
    ApplicationManualCreate,
    ApplicationUpdate,
)
from app.schemas.cv_upload import CVConfirmRequest, CVDraftResponse, CVDuplicate
from app.services import application_analysis as analysis_service
from app.services import cv_upload
from app.services import candidate_notifications as candidate_notification_service
from app.services import audit
from app.services import notifications
from app.services import candidate_comparison as comparison_service
from app.services.audit import AuditAction, AuditContext, AuditResource
from app.services.ai import batch as auto_analyze_service
from app.services.ai import cv_parser
from app.services.ai import monitoring as ai_monitoring
from app.services.ai import provider as ai_provider_service
from app.services.ai.job_analyzer import AIServiceError
from app.services import resume_file as resume_file_service
from app.services.resume_text import extract_resume_text

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Ownership helpers
# ---------------------------------------------------------------------------


def _get_owned_job(db: Session, job_id: int, scope: AccessScope) -> Job:
    """Return the job if it is in the caller's scope, else raise 404."""
    job = job_crud.get_job(db, job_id)
    if job is None or not scope.can_access(job.owner_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return job


def _get_owned_application(db: Session, application_id: int, scope: AccessScope) -> Application:
    """Return the application if its job is in the caller's scope, else raise 404."""
    application = application_crud.get_application(db, application_id)
    if application is None or not scope.can_access(application.job.owner_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Application not found"
        )
    return application


# ---------------------------------------------------------------------------
# Build the ApplicationDetailResponse (reads stored analysis, never calls AI)
# ---------------------------------------------------------------------------


def _build_detail_response(application: Application, base_url: str = "") -> ApplicationDetailResponse:
    """Compose the full detail response for one application.

    Reads the stored AI analysis from PostgreSQL (no provider call), the
    submitted form answers, a browser-usable resume URL and the candidate's
    interviews.
    """
    from app.schemas.application import ApplicantAnswer, ApplicationInterviewSummary

    # Stored analysis (None when not yet analysed or data is unreadable).
    analysis = analysis_service.stored_analysis(application)

    # Submitted form answers from the public application form.
    response = application.application_response
    raw_answers = (response.responses if response is not None else None) or []
    answers: list[ApplicantAnswer] = []
    for ans in raw_answers:
        if not isinstance(ans, dict):
            continue
        answers.append(
            ApplicantAnswer(
                field_id=str(ans.get("field_id") or ans.get("id") or ""),
                key=str(ans.get("key") or ""),
                label=str(ans.get("label") or ""),
                type=str(ans.get("type") or ""),
                value=ans.get("value"),
            )
        )

    # The CV is only served through the authenticated endpoint below; this is
    # its API path (relative to the API base), never a filesystem location.
    resume_url = f"/applications/{application.id}/resume" if application.resume_path else None

    # Interview summaries (lightweight, avoids loading all interview details).
    interviews: list[ApplicationInterviewSummary] = [
        ApplicationInterviewSummary(
            id=interview.id,
            interviewer=interview.interviewer,
            scheduled_at=interview.scheduled_at,
            status=interview.status,
            notes=interview.notes,
        )
        for interview in (application.interviews or [])
    ]

    return ApplicationDetailResponse(
        id=application.id,
        job_id=application.job_id,
        name=application.name,
        email=application.email,
        resume_path=application.resume_path,
        ai_score=application.ai_score,
        application_status=application.application_status,
        analysis_status=application.analysis_status,
        analysis_error=application.analysis_error,
        analysis_started_at=application.analysis_started_at,
        hiring_status=application.hiring_status,
        interview_status=application.interview_status,
        is_candidate=application.is_candidate,
        candidate_at=application.candidate_at,
        source=application.source,
        candidate_notified_at=application.candidate_notified_at,
        candidate_notification=application.candidate_notification,
        created_at=application.created_at,
        submitted_at=application.submitted_at,
        company_name=application.job.company_name,
        position=application.job.position,
        resume_url=resume_url,
        responses=answers,
        analysis=analysis,
        interviews=interviews,
    )


# ---------------------------------------------------------------------------
# List / create
# ---------------------------------------------------------------------------


@router.get("", response_model=list[ApplicationItemResponse])
def list_applications(
    job_id: int | None = Query(None, description="Filter by job (must be owned by the caller)"),
    application_status: str | None = Query(None, description="Filter by application status"),
    hiring_status: HiringStatus | None = Query(None, description="Filter by hiring status"),
    interview_status: InterviewStatus | None = Query(
        None, description="Filter by interview status"
    ),
    candidate_only: bool = Query(False, description="Only return applications that are candidates"),
    search: str | None = Query(None, description="Free-text search on name/email"),
    sort: str = Query("newest", description="Sort order: newest, oldest, match"),
    skip: int = Query(0, ge=0, description="Number of applications to skip"),
    limit: int = Query(50, ge=1, le=200, description="Max applications to return"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> list[Application]:
    """Return the caller's applications.

    Scoped to jobs owned by the caller (every HR user's jobs in an admin
    session). With no ``job_id`` this lists
    applications across all of the caller's jobs; otherwise restricted to that
    job. Supports filters for ``application_status``, ``hiring_status``,
    ``interview_status``, ``candidate_only``, free-text ``search`` and
    ``skip``/``limit`` pagination.
    """
    from app.models.application import ApplicationStatus

    if job_id is not None:
        _get_owned_job(db, job_id, scope)

    app_status: ApplicationStatus | None = None
    if application_status:
        try:
            app_status = ApplicationStatus(application_status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid application_status: {application_status}",
            )

    return application_crud.list_applications(
        db,
        scope.owner_id,
        job_id=job_id,
        application_status=app_status,
        hiring_status=hiring_status,
        interview_status=interview_status,
        candidate_only=candidate_only,
        search=search,
        sort=sort,
        skip=skip,
        limit=limit,
    )


@router.post("", response_model=ApplicationItemResponse, status_code=status.HTTP_201_CREATED)
def create_application(
    job_id: int = Query(..., description="Job the application is applying for"),
    payload: ApplicationManualCreate = ...,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> Application:
    """Record a new application by hand and bump the job's lead count."""
    from app.services import job as job_service

    job = _get_owned_job(db, job_id, scope)
    application = application_crud.create_application(db, job.id, payload.to_create())
    job_service.increment_leads_count(db, job.id)
    audit.record(
        db,
        AuditAction.CREATE_APPLICATION,
        resource_type=AuditResource.APPLICATION,
        resource_id=application.id,
        actor=scope.user,
        details={"job_id": job.id},
        context=audit_ctx,
    )
    return application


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


def _finish_cv_read(
    db: Session,
    reserved: AIAnalysisRun | None,
    *,
    cfg: dict,
    duration_ms: int,
    owner_id: int,
    job_id: int,
    error: BaseException | None,
) -> None:
    """Record how the AI read went (thread pool)."""
    if reserved is not None:
        ai_monitoring.finalize_run(db, reserved, cfg=cfg, duration_ms=duration_ms, error=error)
    else:
        ai_monitoring.record_run(
            db,
            kind=ai_monitoring.KIND_CV_PARSE,
            cfg=cfg,
            duration_ms=duration_ms,
            owner_id=owner_id,
            job_id=job_id,
            error=error,
        )


async def _read_cv_with_ai(
    db: Session, *, owner_id: int, job_id: int, text: str
) -> tuple[cv_parser.CVFacts | None, str, bool]:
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

    async def finish(error: BaseException | None = None) -> None:
        await run_in_threadpool(
            _finish_cv_read,
            db,
            reserved,
            cfg=cfg,
            duration_ms=round((time.monotonic() - started) * 1000),
            owner_id=owner_id,
            job_id=job_id,
            error=error,
        )

    try:
        cfg, reserved = await run_in_threadpool(_reserve_cv_read, db, owner_id, job_id)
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

    unsure: list[str] = []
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
        email_status=email_status,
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


# ---------------------------------------------------------------------------
# Get detail / update / delete
# ---------------------------------------------------------------------------


@router.get("/{application_id}", response_model=ApplicationDetailResponse)
def get_application(
    application_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationDetailResponse:
    """Return a single application/candidate with full detail.

    Never triggers AI — reads only what is already stored in PostgreSQL.
    """
    application = _get_owned_application(db, application_id, scope)
    return _build_detail_response(application)


@router.patch("/{application_id}", response_model=ApplicationDetailResponse)
def update_application(
    application_id: int,
    payload: ApplicationUpdate,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> ApplicationDetailResponse:
    """Update HR-owned fields on an application/candidate."""
    application = _get_owned_application(db, application_id, scope)
    application = application_crud.update_application(db, application, payload)
    # Statuses are enum values (safe to log); other fields only by name.
    changes = payload.model_dump(exclude_unset=True)
    audit.record(
        db,
        AuditAction.UPDATE_APPLICATION,
        resource_type=AuditResource.APPLICATION,
        resource_id=application.id,
        actor=scope.user,
        details={
            "fields": sorted(changes),
            **{
                key: changes[key]
                for key in ("application_status", "hiring_status", "interview_status")
                if key in changes
            },
        },
        context=audit_ctx,
    )
    return _build_detail_response(application)


@router.delete("/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(
    application_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> None:
    """Delete an application/candidate in the caller's scope."""
    application = _get_owned_application(db, application_id, scope)
    job_id = application.job_id
    owner_id = application.job.owner_id
    snapshot = notifications.snapshot_application(application)
    application_crud.delete_application(db, application.id)
    audit.record(
        db,
        AuditAction.DELETE_APPLICATION,
        resource_type=AuditResource.APPLICATION,
        resource_id=application_id,
        actor=scope.user,
        details={"job_id": job_id},
        context=audit_ctx,
    )
    notifications.notify_application_deleted(
        db, owner_id=owner_id, actor=scope.user, job_id=job_id, application_data=snapshot
    )
    return None


# ---------------------------------------------------------------------------
# AI analysis
# ---------------------------------------------------------------------------


@router.post("/{application_id}/analyze", response_model=ApplicationDetailResponse)
def analyze_application(
    application_id: int,
    force: bool = Query(False, description="Re-run even if a completed analysis exists"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationDetailResponse:
    """Run AI analysis on a submitted application.

    Uses the job requirements + submitted form answers + resume text extracted
    from the file stored on disk. Calling this when a completed analysis
    already exists is a no-op unless ``?force=true`` is passed.

    The AI provider is **never** called by ``GET`` requests — only this explicit
    trigger and the background task run on public submissions do that.

    AI never writes ``application_status``, ``hiring_status`` or
    ``interview_status`` — those remain under HR control.
    """
    application = _get_owned_application(db, application_id, scope)
    try:
        analysis_service.start_analysis(db, application, actor_id=scope.user.id, force=force)
    except analysis_service.AnalysisInProgressError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
    except ai_provider_service.AIConfigurationRequiredError as exc:
        # Nothing was attempted or persisted: tell the user to configure AI.
        # The job owner's AI configuration is used, so an admin acting on
        # another HR user's application is told whose setup is missing.
        detail = exc.message
        if application.job.owner_id != scope.user.id:
            detail = (
                "The HR user who owns this job has not set up their AI provider yet, "
                "so this application cannot be analysed."
            )
        raise HTTPException(status_code=exc.status_code, detail=detail) from exc
    except ai_provider_service.AIMonthlyLimitError as exc:
        # Free tier used up for this month; nothing was changed.
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except AIServiceError:
        # A saved key exists but cannot be used: the application is now marked
        # failed with the reason, which the detail response shows.
        return _build_detail_response(application)

    db.expire_all()
    application = _get_owned_application(db, application_id, scope)
    return _build_detail_response(application)


@router.get("/{application_id}/analysis", response_model=ApplicationAnalysisResponse)
def get_application_analysis(
    application_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> ApplicationAnalysisResponse:
    """Return the stored AI analysis for an application.

    This endpoint reads from PostgreSQL only — it never calls the AI provider.
    Use ``POST /{id}/analyze`` to run or re-run the analysis.
    """
    application = _get_owned_application(db, application_id, scope)
    analysis = analysis_service.stored_analysis(application)
    return ApplicationAnalysisResponse(
        application_id=application.id,
        analysis_status=application.analysis_status,
        analysis_error=application.analysis_error,
        analysis_started_at=application.analysis_started_at,
        ai_score=application.ai_score,
        analysis=analysis,
    )


# ---------------------------------------------------------------------------
# CV view / download
# ---------------------------------------------------------------------------


@router.get("/{application_id}/resume", response_class=FileResponse)
def get_application_resume(
    application_id: int,
    download: bool = Query(False, description="Send as an attachment instead of inline"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> FileResponse:
    """Stream the application's CV to its owner (or an admin).

    Inline by default (PDFs open in the browser); ``?download=true`` sends it
    as an attachment named after the candidate. Another user's application
    returns the same 404 as a missing one.
    """
    application = _get_owned_application(db, application_id, scope)
    try:
        resume = resume_file_service.get_resume_file(application)
    except resume_file_service.ResumeUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    return FileResponse(
        resume.path,
        media_type=resume.media_type,
        filename=resume.filename,
        content_disposition_type="attachment" if download else "inline",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---------------------------------------------------------------------------
# Convert to candidate
# ---------------------------------------------------------------------------


@router.post(
    "/{application_id}/convert-to-candidate",
    response_model=ApplicationDetailResponse,
    status_code=status.HTTP_200_OK,
)
def convert_to_candidate(
    application_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> ApplicationDetailResponse:
    """Move an application into the candidate (hiring/interview) pipeline.

    Idempotent: calling this again on an application that is already a
    candidate is safe and returns the existing candidate record. An application
    can never produce more than one candidate because the candidate *is* that
    application row.

    AI analysis is not required before converting — HR may move an application
    to the candidate pipeline at any point.
    """
    application = _get_owned_application(db, application_id, scope)
    already_candidate = application.candidate_at is not None
    application = analysis_service.convert_to_candidate(db, application)
    if not already_candidate:
        audit.record(
            db,
            AuditAction.CONVERT_TO_CANDIDATE,
            resource_type=AuditResource.APPLICATION,
            resource_id=application.id,
            actor=scope.user,
            details={"job_id": application.job_id},
            context=audit_ctx,
        )
    return _build_detail_response(application)


# ---------------------------------------------------------------------------
# Auto-analyze batch endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/auto-analyze/available",
    response_model=AutoAnalyzeAvailableResponse,
    status_code=status.HTTP_200_OK,
)
def get_auto_analyze_available(
    job_id: int | None = Query(default=None, description="Optional job filter"),
    company: str | None = Query(default=None, max_length=255, description="Company filter"),
    position: str | None = Query(default=None, max_length=255, description="Position filter"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> AutoAnalyzeAvailableResponse:
    """Count applications Auto Analyze would pick, plus the filter choices.

    Eligible = in the caller's scope, ``application_status=new`` and never
    analysed. Empty/omitted filters mean "All". ``options`` lists every
    company/position pair that has eligible applications.
    """
    count = auto_analyze_service.get_available_new_count(
        db,
        scope.owner_id,
        job_id=job_id,
        company=(company or "").strip() or None,
        position=(position or "").strip() or None,
    )
    options = auto_analyze_service.get_filter_options(db, scope.owner_id)
    return AutoAnalyzeAvailableResponse(count=count, options=options)


@router.post(
    "/auto-analyze",
    response_model=AutoAnalyzeStartResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_auto_analyze(
    request: AutoAnalyzeStartRequest,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
    audit_ctx: AuditContext = Depends(get_audit_context),
) -> AutoAnalyzeStartResponse:
    """Start a new auto-analyze batch.

    Selects eligible applications (new, never analysed, matching the
    optional company/position/job filters) in the requested order, up to
    ``count``, creates a batch, and returns immediately. The analysis runs in the
    background - poll GET /applications/auto-analyze/{batch_id} for progress.

    Raises:
        422: If count is not in 1-1000 range or order is invalid.
        400: If no NEW applications are available.
    """
    # Validate job_id if provided
    if request.job_id is not None:
        _get_owned_job(db, request.job_id, scope)

    # Fail before creating a batch when the user's AI credentials are missing
    # or unusable, instead of failing every selected application. An admin
    # batch spans several HR users, each analysed with their own AI
    # configuration, so it is checked per application while it runs.
    batch_count = request.count
    if not scope.is_admin:
        try:
            cfg = ai_provider_service.resolve_for_user(db, scope.user.id)
            ai_provider_service.ensure_cv_quota(db, scope.user.id, cfg)
        except AIServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        # On the free tier, select no more applications than may still run
        # today (the response still reports what was requested).
        remaining = ai_provider_service.remaining_cv_checks(db, scope.user.id, cfg)
        if remaining is not None:
            batch_count = min(batch_count, remaining)

    available = auto_analyze_service.get_available_new_count(
        db,
        scope.owner_id,
        job_id=request.job_id,
        company=request.company,
        position=request.position,
    )
    try:
        batch = auto_analyze_service.create_auto_analyze_batch(
            db,
            scope.user,
            count=batch_count,
            order=request.order,
            job_id=request.job_id,
            company=request.company,
            position=request.position,
            all_owners=scope.is_admin,
        )
    except auto_analyze_service.InvalidBatchSizeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.message,
        ) from exc
    except auto_analyze_service.NoAvailableApplicationsError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=exc.message,
        ) from exc
    except auto_analyze_service.AutoAnalyzeError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=exc.message,
        ) from exc

    selected = len(batch.application_ids)
    audit.record(
        db,
        AuditAction.AI_BATCH_STARTED,
        resource_type=AuditResource.AI_ANALYSIS,
        resource_id=batch.id,
        actor=scope.user,
        details={"selected": selected, "order": request.order},
        context=audit_ctx,
    )

    # Capture the initial queued status before dispatching
    initial_status = batch.status.value

    # Dispatch via Transactional Outbox for at-least-once Celery delivery
    from app.services import outbox as outbox_service

    outbox_service.record_and_dispatch(
        db,
        event_type="dispatch_batch_analysis",
        payload={"batch_id": batch.id},
    )

    return AutoAnalyzeStartResponse(
        batch_id=batch.id,
        requested_count=request.count,
        selected_count=selected,
        available_count=available,
        remaining_count=max(available - selected, 0),
        status=initial_status,
    )


@router.get(
    "/auto-analyze/{batch_id}",
    response_model=AutoAnalyzeProgressResponse,
    status_code=status.HTTP_200_OK,
)
def get_auto_analyze_progress(
    batch_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> AutoAnalyzeProgressResponse:
    """Get the current progress of an auto-analyze batch.

    Returns the batch status and progress statistics.
    """
    progress = auto_analyze_service.get_batch_progress(
        db,
        batch_id,
        scope.owner_id,
    )
    if progress is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Batch not found",
        )
    return AutoAnalyzeProgressResponse(**progress)


@router.post(
    "/auto-analyze/{batch_id}/cancel",
    response_model=AutoAnalyzeProgressResponse,
    status_code=status.HTTP_200_OK,
)
def cancel_auto_analyze(
    batch_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> AutoAnalyzeProgressResponse:
    """Cancel a running or queued auto-analyze batch.

    The batch will finish processing the current application if already
    analyzing, but no new applications will be started.
    """
    batch = batch_crud.get_batch(db, batch_id, scope.owner_id)
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Batch not found",
        )

    batch = batch_crud.cancel_batch(db, batch)

    return AutoAnalyzeProgressResponse(
        batch_id=batch.id,
        status=batch.status.value,
        total=batch.total,
        processed=batch.processed,
        successful=batch.successful_count,
        failed=batch.failed_count,
        skipped=batch.skipped_count,
        remaining=batch.remaining,
        current_application_id=batch.current_application_id,
        created_at=batch.created_at,
        finished_at=batch.finished_at,
    )


# ---------------------------------------------------------------------------
# Candidate Comparison Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/{application_id}/comparison",
    status_code=status.HTTP_200_OK,
)
def get_application_comparison(
    application_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> dict:
    """Get relative competitiveness metrics for one application.

    Returns comparative statistics showing how this candidate ranks relative to
    other analyzed candidates for the same job. Returns null if the application
    has not been analyzed yet.

    The comparison includes:
    - Requirements fit score (independent AI analysis)
    - Relative percentile (compared to other candidates for this job)
    - Comparison pool size (number of analyzed candidates)
    - Rank within the pool

    Important: Comparison is ONLY within the same job and ONLY includes
    candidates whose analysis has completed.
    """
    application = _get_owned_application(db, application_id, scope)

    try:
        comparison = comparison_service.calculate_candidate_comparison(
            db,
            application_id=application_id,
            job_id=application.job_id,
            hr_user_id=scope.owner_id,
        )

        if comparison is None:
            return {
                "application_id": application_id,
                "job_id": application.job_id,
                "has_comparison": False,
                "reason": "Application has not been analyzed yet",
            }

        return {
            "has_comparison": True,
            **comparison.to_dict(),
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.get(
    "/jobs/{job_id}/comparisons",
    status_code=status.HTTP_200_OK,
)
def get_job_comparisons(
    job_id: int,
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> dict:
    """Get comparative analysis for all candidates in a job.

    Returns relative competitiveness metrics for every analyzed application
    in the specified job. Useful for displaying a ranked list or
    understanding the overall candidate pool quality.

    Only includes applications with completed AI analysis.
    """
    # Verify job ownership
    _get_owned_job(db, job_id, scope)

    comparisons = comparison_service.calculate_job_comparisons(
        db,
        job_id=job_id,
        hr_user_id=scope.owner_id,
    )

    return {
        "job_id": job_id,
        "total_analyzed": len(comparisons),
        "comparisons": [comp.to_dict() for comp in comparisons],
    }
