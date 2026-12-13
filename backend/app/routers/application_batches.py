"""Auto-analyze batches under /api/applications/auto-analyze."""



from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.crud import batch as batch_crud
from app.dependencies.audit import get_audit_context
from app.dependencies.auth import AccessScope, get_access_scope
from app.routers.application_helpers import (
    _get_owned_job,
)
from app.schemas.application import (
    AutoAnalyzeAvailableResponse,
    AutoAnalyzeFilterOption,
    AutoAnalyzeProgressResponse,
    AutoAnalyzeStartRequest,
    AutoAnalyzeStartResponse,
)
from app.services import audit
from app.services.ai import batch as auto_analyze_service
from app.services.ai import provider as ai_provider_service
from app.services.ai.errors import AIServiceError
from app.services.audit import AuditAction, AuditContext, AuditResource

router = APIRouter()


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
    return AutoAnalyzeAvailableResponse(
        count=count, options=[AutoAnalyzeFilterOption.model_validate(option) for option in options]
    )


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
