"""Candidate data retention: personal data is not kept longer than needed.

``CANDIDATE_DATA_RETENTION_DAYS`` (default 183, about 6 months; 0 turns it
off) bounds how long a candidate's data stays once nothing happens with it.
A daily Celery beat task (:func:`app.tasks.retention.purge_expired_candidate_data_task`)
deletes:

* **Applications** with no activity for that long (submitted, status
  changed, interview held or updated) whose candidate was **not hired**:
  the row and everything hanging off it (answers, status history,
  interviews, notification emails, batch items cascade in the database),
  then their stored files (the CV and any other file the form took).
  Hired candidates are kept: they are now the company's own staff records.
  An application whose AI analysis is still running is left for the next run.
* **Candidate portal accounts** that have no application left and have not
  signed in for that long, with their profile image.
* **Export files** (tables of candidates) a day after they were made.
* **Orphaned CV files**: stored under ``resumes/`` but no longer referenced
  by any application (its job or HR account was deleted, which cascades the
  rows in the database but cannot reach the files), after a day's grace so
  an upload still being saved is never taken.

In-app notifications that name a candidate already expire after 90 days
(``app.services.notifications.purge_old``); CV drafts after their token
(``cv_upload.sweep_expired_drafts``). Database backups keep deleted rows
until they rotate out (see docs/operations/DATABASE_BACKUP_AND_RECOVERY.md).
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import and_, delete, exists, func, not_, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.file_storage import StorageError, get_file_storage, validate_key
from app.models.application import AnalysisStatus, Application, ApplicationStatus
from app.models.application_form import ApplicationResponse
from app.models.application_status_history import ApplicationStatusHistory
from app.models.candidate_account import CandidateAccount
from app.models.interview import Interview
from app.services import audit

logger = logging.getLogger(__name__)

#: Rows deleted per transaction: a long backlog never holds one huge lock.
BATCH_SIZE = 200
#: Export files hold whole candidate tables; nobody fetches them later.
EXPORT_FILE_TTL = timedelta(days=1)
#: An unreferenced CV younger than this may belong to a submission in flight.
ORPHAN_GRACE = timedelta(days=1)
_PROFILE_URL_PREFIX = "/uploads/profile/"


@dataclass
class RetentionResult:
    applications: int = 0
    files: int = 0
    candidate_accounts: int = 0
    exports: int = 0
    orphaned_files: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


def retention_cutoff(now: datetime | None = None) -> datetime | None:
    """Activity older than this is expired; ``None`` when retention is off."""
    days = settings.CANDIDATE_DATA_RETENTION_DAYS
    if days <= 0:
        return None
    return (now or datetime.now(timezone.utc)) - timedelta(days=days)


def _expired_applications(cutoff: datetime):
    """Applications with no activity since ``cutoff`` that may be deleted."""
    recent_status = exists().where(
        ApplicationStatusHistory.application_id == Application.id,
        ApplicationStatusHistory.created_at >= cutoff,
    )
    recent_interview = exists().where(
        Interview.candidate_id == Application.id,
        or_(Interview.scheduled_at >= cutoff, Interview.updated_at >= cutoff),
    )
    return select(Application.id).where(
        Application.application_status != ApplicationStatus.HIRED,
        Application.analysis_status != AnalysisStatus.ANALYZING,
        func.coalesce(Application.submitted_at, Application.created_at) < cutoff,
        Application.created_at < cutoff,
        not_(recent_status),
        not_(recent_interview),
    )


def stored_file_keys(application: Application, response: ApplicationResponse | None) -> set[str]:
    """Every stored file of an application: its CV and any other form file."""
    candidates = [application.resume_path or ""]
    for answer in (response.responses if response else None) or []:
        if isinstance(answer, dict) and answer.get("type") == "file":
            candidates.append(str(answer.get("value") or ""))
    keys = set()
    for value in candidates:
        try:
            keys.add(validate_key(value))
        except ValueError:
            continue
    return keys


def delete_stored_files(keys: set[str]) -> int:
    """Delete files after the rows are gone (best effort; never raises)."""
    storage = get_file_storage()
    removed = 0
    for key in sorted(keys):
        try:
            storage.delete(key)
            removed += 1
        except (StorageError, ValueError):
            logger.warning("Retention: could not delete stored file %s", key)
    return removed


def _purge_applications(db: Session, cutoff: datetime, result: RetentionResult) -> None:
    while True:
        ids = list(db.scalars(_expired_applications(cutoff).order_by(Application.id).limit(BATCH_SIZE)))
        if not ids:
            return
        rows = db.execute(
            select(Application, ApplicationResponse)
            .outerjoin(ApplicationResponse, ApplicationResponse.application_id == Application.id)
            .where(Application.id.in_(ids))
        ).all()
        keys: set[str] = set()
        for application, response in rows:
            keys |= stored_file_keys(application, response)
        # Children go with the row (ON DELETE CASCADE / SET NULL).
        db.execute(delete(Application).where(Application.id.in_(ids)).execution_options(synchronize_session=False))
        db.commit()
        result.applications += len(ids)
        result.files += delete_stored_files(keys)


def _purge_candidate_accounts(db: Session, cutoff: datetime, result: RetentionResult) -> None:
    has_application = exists().where(Application.candidate_account_id == CandidateAccount.id)
    stale = and_(
        not_(has_application),
        func.coalesce(CandidateAccount.last_login_at, CandidateAccount.created_at) < cutoff,
        CandidateAccount.updated_at < cutoff,
    )
    while True:
        accounts = db.execute(
            select(CandidateAccount.id, CandidateAccount.profile_image).where(stale).order_by(CandidateAccount.id).limit(BATCH_SIZE)
        ).all()
        if not accounts:
            return
        ids = [account_id for account_id, _ in accounts]
        db.execute(delete(CandidateAccount).where(CandidateAccount.id.in_(ids)).execution_options(synchronize_session=False))
        db.commit()
        result.candidate_accounts += len(ids)
        images = {
            f"profile/{Path(image).name}"
            for _, image in accounts
            if image and image.startswith(_PROFILE_URL_PREFIX)
        }
        result.files += delete_stored_files({key for key in images if _is_key(key)})


def _is_key(value: str) -> bool:
    try:
        validate_key(value)
        return True
    except ValueError:
        return False


def _purge_exports(now: datetime, result: RetentionResult) -> None:
    storage = get_file_storage()
    cutoff = (now - EXPORT_FILE_TTL).timestamp()
    try:
        old = [key for key, modified in storage.keys("exports") if modified < cutoff]
    except StorageError:
        logger.warning("Retention: could not list export files")
        return
    result.exports += delete_stored_files(set(old))


def _referenced_resume_keys(db: Session) -> set[str]:
    keys = {path for path in db.scalars(select(Application.resume_path).where(Application.resume_path != "")) if path}
    for responses in db.scalars(select(ApplicationResponse.responses)):
        for answer in responses or []:
            if isinstance(answer, dict) and answer.get("type") == "file" and answer.get("value"):
                keys.add(str(answer["value"]))
    return keys


def _purge_orphaned_resumes(db: Session, now: datetime, result: RetentionResult) -> None:
    storage = get_file_storage()
    cutoff = (now - ORPHAN_GRACE).timestamp()
    try:
        old = [key for key, modified in storage.keys("resumes") if modified < cutoff]
    except StorageError:
        logger.warning("Retention: could not list stored CVs")
        return
    if not old:
        return
    referenced = _referenced_resume_keys(db)
    result.orphaned_files += delete_stored_files({key for key in old if key not in referenced})


def purge_expired_candidate_data(db: Session, now: datetime | None = None) -> RetentionResult:
    """Delete what the retention policy says must go; return the counts."""
    now = now or datetime.now(timezone.utc)
    result = RetentionResult()
    _purge_exports(now, result)
    _purge_orphaned_resumes(db, now, result)
    cutoff = retention_cutoff(now)
    if cutoff is None:
        return result
    _purge_applications(db, cutoff, result)
    _purge_candidate_accounts(db, cutoff, result)
    if result.applications or result.candidate_accounts:
        # Counts only: the audit log must not keep what was just deleted.
        audit.record(
            db,
            audit.AuditAction.RETENTION_PURGE,
            resource_type=audit.AuditResource.APPLICATION,
            details={**result.as_dict(), "retention_days": settings.CANDIDATE_DATA_RETENTION_DAYS},
        )
    logger.info("Candidate data retention: %s", result.as_dict())
    return result
