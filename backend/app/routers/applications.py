"""Application/candidate API endpoints (the Applications menu's backend).

Every endpoint here works on ``applications`` rows; a "candidate" is an
application HR moved into the hiring pipeline (``candidate_at`` set).

Access: an HR user works on applications of their own jobs; an admin session
works on every HR user's applications with the same actions (see
``dependencies.auth.AccessScope``). Out-of-scope rows behave like missing ones.

The /api/applications prefix is served by four routers (``app.main``):

* this one: list, create, detail, update, delete, AI analysis, resume, convert;
* ``application_cv``: HR CV upload (draft, confirm) and the candidate email;
* ``application_batches``: auto-analyze batches;
* ``application_comparisons``: candidate comparison within a job.

GET    /api/applications               — list applications (in the caller's scope)
POST   /api/applications               — create an application manually
GET    /api/applications/{id}          — get full application detail
PATCH  /api/applications/{id}          — update HR-owned fields
DELETE /api/applications/{id}          — delete application
POST   /api/applications/{id}/analyze  — run AI analysis (reads resume from disk)
GET    /api/applications/{id}/analysis — read stored AI analysis (never calls AI)
POST   /api/applications/{id}/convert-to-candidate — move to candidate pipeline
GET    /api/applications/{id}/resume   — view (inline) or download the stored CV
"""



from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.crud import application as application_crud
from app.dependencies.audit import get_audit_context
from app.dependencies.auth import AccessScope, get_access_scope
from app.models.application import Application, HiringStatus, InterviewStatus
from app.routers.application_helpers import (
    _build_detail_response,
    _get_owned_application,
    _get_owned_job,
)
from app.schemas.application import (
    ApplicationDetailResponse,
    ApplicationItemResponse,
    ApplicationManualCreate,
    ApplicationUpdate,
)
from app.schemas.application_analysis import ApplicationAnalysisResponse
from app.services import application_analysis as analysis_service
from app.services import audit, notifications
from app.services import resume_file as resume_file_service
from app.services.ai import provider as ai_provider_service
from app.services.ai.errors import AIServiceError
from app.services.audit import AuditAction, AuditContext, AuditResource

router = APIRouter()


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
    payload: ApplicationManualCreate = Body(...),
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


@router.get("/{application_id}/resume", response_class=Response)
def get_application_resume(
    application_id: int,
    download: bool = Query(False, description="Send as an attachment instead of inline"),
    db: Session = Depends(get_db),
    scope: AccessScope = Depends(get_access_scope),
) -> Response:
    """Send the application's CV to its owner (or an admin).

    Inline by default (PDFs open in the browser); ``?download=true`` sends it
    as an attachment named after the candidate. Another user's application
    returns the same 404 as a missing one.
    """
    application = _get_owned_application(db, application_id, scope)
    try:
        resume = resume_file_service.get_resume_file(application)
    except resume_file_service.ResumeUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    return resume_file_service.resume_response(resume, download=download)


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
