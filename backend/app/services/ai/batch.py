"""Auto-analyze batch service for processing multiple applications.

Provides the business logic for:
- Counting eligible applications (new and never analysed), with optional
  company/position/job filters applied in SQL
- Creating analysis batches
- Tracking progress
- Canceling batches

The analysis itself runs in ``app.tasks.ai_analysis``.

Scope: an HR user's batch only picks their own applications. A batch started
from an admin session (``all_owners=True``) picks eligible applications of
every HR user; each application is still analysed with its job owner's AI
configuration, exactly like a manual analysis.
"""

import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crud import batch as batch_crud
from app.crud.query_utils import owner_filter
from app.models.analysis_batch import AnalysisBatch
from app.models.application import AnalysisStatus, Application, ApplicationStatus
from app.models.job import Job
from app.models.user import User

logger = logging.getLogger(__name__)

#: Maximum number of resumes that can be analyzed in a single batch
MAX_BATCH_SIZE = 1000

#: Minimum number of resumes that can be analyzed in a single batch
MIN_BATCH_SIZE = 1


class AutoAnalyzeError(Exception):
    """Base exception for auto-analyze errors."""

    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(message)


class InvalidBatchSizeError(AutoAnalyzeError):
    """Raised when the batch size is out of valid range."""

    def __init__(self, message: str = "Invalid batch size"):
        super().__init__(message, status_code=422)


class NoAvailableApplicationsError(AutoAnalyzeError):
    """Raised when there are no NEW applications to analyze."""

    def __init__(self, message: str = "No new applications available"):
        super().__init__(message, status_code=400)


class BatchNotFoundError(AutoAnalyzeError):
    """Raised when a batch ID is not found or not owned by the user."""

    def __init__(self, message: str = "Batch not found"):
        super().__init__(message, status_code=404)


#: Never-analysed states (``PENDING`` is the legacy spelling of ``NEW``).
#: Completed, running and failed analyses are not picked up automatically;
#: HR retries a failed one from the application itself.
ELIGIBLE_ANALYSIS_STATUSES = (AnalysisStatus.NEW, AnalysisStatus.PENDING)


def _eligible_filter(
    owner_id: int | None,
    *,
    job_id: int | None = None,
    company: str | None = None,
    position: str | None = None,
) -> list:
    """SQL conditions for applications Auto Analyze may pick.

    Owned by the HR user (``owner_id=None``: any HR user), still
    ``application_status = new`` and never analysed. ``None`` filters ("All")
    add no condition.
    """
    conditions = [
        owner_filter(Job.owner_id, owner_id),
        Application.application_status == ApplicationStatus.NEW,
        Application.analysis_status.in_(ELIGIBLE_ANALYSIS_STATUSES),
    ]
    if job_id is not None:
        conditions.append(Application.job_id == job_id)
    if company is not None:
        conditions.append(Job.company_name == company)
    if position is not None:
        conditions.append(Job.position == position)
    return conditions


def _get_eligible_application_ids(
    db: Session,
    owner_id: int | None,
    *,
    order: str = "oldest",
    limit: int | None = None,
    job_id: int | None = None,
    company: str | None = None,
    position: str | None = None,
) -> list[int]:
    """Return IDs of eligible applications, ordered and limited in PostgreSQL.

    Args:
        db: Database session.
        owner_id: The HR user's ID for ownership scoping (``None`` = all HR users).
        order: "oldest" for created_at ASC, "newest" for created_at DESC.
        limit: Maximum number of application IDs to return (None for unlimited).
        job_id / company / position: Optional filters (``None`` = all).
    """
    query = (
        select(Application.id)
        .join(Application.job)
        .where(*_eligible_filter(owner_id, job_id=job_id, company=company, position=position))
    )

    # Ordering: created_at ASC/DESC, then id for determinism
    if order == "newest":
        query = query.order_by(Application.created_at.desc(), Application.id.desc())
    else:  # oldest (default)
        query = query.order_by(Application.created_at.asc(), Application.id.asc())

    if limit is not None:
        query = query.limit(limit)

    return list(db.execute(query).scalars().all())


def get_available_new_count(
    db: Session,
    owner_id: int | None,
    *,
    job_id: int | None = None,
    company: str | None = None,
    position: str | None = None,
) -> int:
    """Count eligible applications (a COUNT query; no rows are loaded)."""
    query = (
        select(func.count(Application.id))
        .join(Application.job)
        .where(*_eligible_filter(owner_id, job_id=job_id, company=company, position=position))
    )
    return db.execute(query).scalar_one()


def get_filter_options(db: Session, owner_id: int | None) -> list[dict[str, Any]]:
    """Company/position pairs that currently have eligible applications.

    Feeds the Company and Position dropdowns, with the number of eligible
    applications per pair, so HR only sees choices that can select something.
    """
    query = (
        select(Job.company_name, Job.position, func.count(Application.id))
        .join(Application.job)
        .where(*_eligible_filter(owner_id))
        .group_by(Job.company_name, Job.position)
        .order_by(Job.company_name, Job.position)
    )
    return [
        {"company_name": company, "position": position, "count": count}
        for company, position, count in db.execute(query).all()
    ]


def create_auto_analyze_batch(
    db: Session,
    current_user: User,
    *,
    count: int,
    order: str = "oldest",
    job_id: int | None = None,
    company: str | None = None,
    position: str | None = None,
    all_owners: bool = False,
) -> AnalysisBatch:
    """Create a new auto-analyze batch and return it.

    This selects the eligible NEW applications, creates a batch record,
    and returns it. The actual analysis runs in the background.

    Args:
        db: Database session.
        current_user: The authenticated HR user.
        count: Number of applications to analyze (1-1000).
        order: "oldest" or "newest" for processing order.
        job_id: Optional job filter.
        all_owners: Admin session: pick eligible applications of every HR
            user instead of only ``current_user``'s own.

    Returns:
        The created AnalysisBatch.

    Raises:
        InvalidBatchSizeError: If count is not in 1-1000 range.
        NoAvailableApplicationsError: If no NEW applications are available.
    """
    # Validate count
    if not isinstance(count, int) or count < MIN_BATCH_SIZE or count > MAX_BATCH_SIZE:
        raise InvalidBatchSizeError(
            f"Batch size must be between {MIN_BATCH_SIZE} and {MAX_BATCH_SIZE}."
        )

    if order not in ("oldest", "newest"):
        raise AutoAnalyzeError("Order must be 'oldest' or 'newest'.", status_code=422)

    # Get eligible application IDs
    application_ids = _get_eligible_application_ids(
        db,
        None if all_owners else current_user.id,
        order=order,
        limit=count,
        job_id=job_id,
        company=company,
        position=position,
    )

    if not application_ids:
        # Nothing matches: no batch, and the AI provider is never called.
        raise NoAvailableApplicationsError(
            "No new, unanalyzed applications match these filters."
        )

    # Cap to available count if user requested more than available
    selected_count = len(application_ids)

    # Create the batch
    batch = batch_crud.create_batch(
        db,
        owner_id=current_user.id,
        application_ids=application_ids,
    )

    logger.info(
        "Created auto-analyze batch: batch_id=%s owner_id=%s requested=%d selected=%d "
        "order=%s job_id=%s company_filter=%s position_filter=%s",
        batch.id,
        current_user.id,
        count,
        selected_count,
        order,
        job_id,
        company is not None,
        position is not None,
    )

    return batch


def get_batch_progress(
    db: Session,
    batch_id: int,
    owner_id: int | None,
) -> dict[str, Any] | None:
    """Get the current progress of a batch.

    Args:
        db: Database session.
        batch_id: The batch ID.
        owner_id: The owner's ID for authorization (``None`` = any owner).

    Returns:
        Dictionary with batch progress info, or None if not found.
    """
    batch = batch_crud.get_batch(db, batch_id, owner_id)
    if batch is None:
        return None

    return {
        "batch_id": batch.id,
        "status": batch.status.value,
        "total": batch.total,
        "processed": batch.processed,
        "successful": batch.successful_count,
        "failed": batch.failed_count,
        "skipped": batch.skipped_count,
        "remaining": batch.remaining,
        "current_application_id": batch.current_application_id,
        "created_at": batch.created_at,
        "finished_at": batch.finished_at,
    }


