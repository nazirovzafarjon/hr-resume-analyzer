"""In-app notifications for the HR panel: the header inbox and sidebar badges.

Every action that changes something an HR user owns ends as one row in their
inbox (``notifications``), whoever did it: the user in the CRM or the Telegram
bot, an administrator, a candidate applying, or the system finishing an AI
analysis or reminding about an interview.

Where events come from
----------------------
* **Audited actions** (``project_audit_entry``): ``audit.record`` hands every
  action it stored to this module, and the ones listed in ``_AUDIT_HANDLERS``
  become notifications for the owner of the record (job, application or
  interview) or the account. One hook covers the CRM routers and the bot alike.
* **Deletions** (``notify_*_deleted``): the record is gone after the commit,
  so the caller passes the owner and the snapshot it captured before.
* **System events**, staged inside the transaction that causes them, so the
  notification exists exactly when the change commits: a new application from
  outside (``stage_application_received``), a finished manual AI analysis
  (``stage_analysis_result``), a finished auto-analyze batch
  (``stage_batch_completed``). Upcoming interviews are found by a Celery beat
  scan (``scan_upcoming_interviews``), written at most once each.

Rules
-----
* **Best effort.** A notification never breaks the action it reports: the
  post-commit helpers log and swallow their own errors.
* **Small, safe snapshots.** ``data`` keeps only allow-listed display fields
  (``_DATA_FIELDS``), short strings and integers: never contact details,
  resume text, notes, credentials or URLs.
* **Recipient only.** Every read and write is filtered by the caller's own
  ``user_id``; no endpoint takes another user's id.
* **Live.** After a commit that stored notifications, each recipient's open
  HR streams get a content-free ping (``support_realtime``), and the CRM
  reloads the inbox through the authenticated REST endpoints.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.database import rollback_quietly
from app.crud.query_utils import affected_rows

from app.crud.query_utils import owner_filter
from app.models.application import Application, ApplicationStatus
from app.models.interview import Interview, InterviewStatus
from app.models.job import Job
from app.models.notification import Notification
from app.models.user import User
from app.schemas.notifications import (
    NotificationData,
    NotificationItem,
    NotificationPage,
    NotificationSummary,
    NotificationType,
)
from app.services import support_realtime

logger = logging.getLogger(__name__)

#: Newest events one summary lists.
RECENT_LIMIT = 30
#: Most events one ``GET /notifications`` page returns.
MAX_PAGE_LIMIT = 50
#: Rows older than this are deleted by the daily clean-up.
RETENTION = timedelta(days=90)
#: An interview is "upcoming" when it starts within this window (the same 24h
#: the Telegram reminder uses).
UPCOMING_WINDOW = timedelta(hours=24)

#: Allowed ``data`` keys and their type. Anything else is dropped.
_DATA_FIELDS: dict[str, type] = {
    "candidate_name": str,
    "position": str,
    "company": str,
    "field": str,
    "status": str,
    "score": int,
    "scheduled_at": str,
    "total": int,
    "succeeded": int,
    "failed": int,
}
_MAX_STRING = 200

#: Status fields of an application, in the order one notification reports them.
_STATUS_FIELDS = ("application_status", "hiring_status", "interview_status")

#: ``Session.info`` key holding the recipients to ping after the next commit.
_PENDING_KEY = "notifications.pending_recipients"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """Timezone-aware UTC (naive values are treated as UTC, as elsewhere)."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------


def _clean_data(values: dict[str, Any]) -> dict[str, Any] | None:
    """Keep only allow-listed, well-typed, size-limited display values."""
    cleaned: dict[str, Any] = {}
    for key, value in values.items():
        expected = _DATA_FIELDS.get(key)
        if expected is None or value is None:
            continue
        value = getattr(value, "value", value)  # enums -> their value
        if isinstance(value, datetime):
            value = _as_utc(value).isoformat()
        if expected is int:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            cleaned[key] = int(round(value))
        elif isinstance(value, str):
            text = value.strip()[:_MAX_STRING]
            if text:
                cleaned[key] = text
    return cleaned or None


def _remember_recipient(db: Session, user_id: int) -> None:
    db.info.setdefault(_PENDING_KEY, set()).add(user_id)


@event.listens_for(Session, "after_commit")
def _ping_recipients(session: Session) -> None:
    """Wake the recipients' open streams once their notifications are committed."""
    recipients = session.info.pop(_PENDING_KEY, None)
    if recipients:
        support_realtime.publish_notification(recipients)


@event.listens_for(Session, "after_soft_rollback")
def _forget_recipients(session: Session, previous_transaction) -> None:
    session.info.pop(_PENDING_KEY, None)


def stage(
    db: Session,
    *,
    user_id: int,
    type: NotificationType,
    actor_id: int | None = None,
    job_id: int | None = None,
    application_id: int | None = None,
    interview_id: int | None = None,
    data: dict[str, Any] | None = None,
) -> Notification:
    """Add a notification to the caller's transaction; it is stored by their commit."""
    notification = Notification(
        user_id=user_id,
        type=type.value,
        actor_user_id=actor_id,
        job_id=job_id,
        application_id=application_id,
        interview_id=interview_id,
        data=_clean_data(data or {}),
    )
    db.add(notification)
    _remember_recipient(db, user_id)
    return notification


def emit(db: Session, **kwargs: Any) -> None:
    """Store one notification on its own, after the caller's change committed.

    Never raises: a failure is logged and rolled back, and the action the
    notification reports stays saved (see the module docstring).
    """
    try:
        stage(db, **kwargs)
        db.commit()
    except Exception:  # noqa: BLE001 -- a notification must never fail the action
        logger.exception("Could not store notification: type=%s", kwargs.get("type"))
        rollback_quietly(db)


def _job_data(job: Job) -> dict[str, Any]:
    return {"position": job.position, "company": job.company_name}


def _application_data(application: Application) -> dict[str, Any]:
    data: dict[str, Any] = {"candidate_name": application.name}
    if application.job is not None:
        data.update(_job_data(application.job))
    return data


def _interview_data(interview: Interview) -> dict[str, Any]:
    data: dict[str, Any] = {"scheduled_at": interview.scheduled_at}
    if interview.candidate is not None:
        data.update(_application_data(interview.candidate))
    return data


def _actor_id(actor: User | None) -> int | None:
    return actor.id if actor is not None else None


# -- System events, staged in the transaction that causes them ---------------


def stage_application_received(db: Session, application: Application) -> None:
    """A candidate applied from outside (form, portal, bot); the caller commits."""
    if application.job is None:
        return
    stage(
        db,
        user_id=application.job.owner_id,
        type=NotificationType.APPLICATION_RECEIVED,
        job_id=application.job_id,
        application_id=application.id,
        data=_application_data(application),
    )


def stage_analysis_result(db: Session, application: Application) -> None:
    """A manual AI analysis finished or failed; the caller commits."""
    from app.models.application import AnalysisStatus

    if application.job is None:
        return
    status = getattr(application.analysis_status, "value", application.analysis_status)
    data = _application_data(application)
    if status == AnalysisStatus.COMPLETED.value:
        kind = NotificationType.AI_ANALYSIS_COMPLETED
        data["score"] = application.ai_score
    elif status == AnalysisStatus.FAILED.value:
        kind = NotificationType.AI_ANALYSIS_FAILED
    else:
        return
    stage(
        db,
        user_id=application.job.owner_id,
        type=kind,
        job_id=application.job_id,
        application_id=application.id,
        data=data,
    )


def stage_batch_completed(db: Session, batch) -> None:
    """An auto-analyze batch finished; the caller commits."""
    stage(
        db,
        user_id=batch.owner_id,
        type=NotificationType.AI_BATCH_COMPLETED,
        data={
            "total": batch.total,
            "succeeded": batch.successful_count,
            "failed": batch.failed_count,
        },
    )


# -- Deletions (the record is gone, so the caller passes what it captured) ----


def notify_job_deleted(db: Session, *, owner_id: int, actor: User | None, job_data: dict) -> None:
    emit(
        db,
        user_id=owner_id,
        type=NotificationType.JOB_DELETED,
        actor_id=_actor_id(actor),
        data=job_data,
    )


def notify_application_deleted(
    db: Session, *, owner_id: int, actor: User | None, job_id: int | None, application_data: dict
) -> None:
    emit(
        db,
        user_id=owner_id,
        type=NotificationType.APPLICATION_DELETED,
        actor_id=_actor_id(actor),
        job_id=job_id,
        data=application_data,
    )


def notify_interview_deleted(
    db: Session,
    *,
    hr_id: int,
    actor: User | None,
    application_id: int | None,
    interview_data: dict,
) -> None:
    emit(
        db,
        user_id=hr_id,
        type=NotificationType.INTERVIEW_DELETED,
        actor_id=_actor_id(actor),
        application_id=application_id,
        data=interview_data,
    )


def snapshot_job(job: Job) -> dict[str, Any]:
    """Display data of a job about to be deleted."""
    return _job_data(job)


def snapshot_application(application: Application) -> dict[str, Any]:
    """Display data of an application about to be deleted."""
    return _application_data(application)


def snapshot_interview(interview: Interview) -> dict[str, Any]:
    """Display data of an interview about to be deleted."""
    return _interview_data(interview)


# -- Audited actions ----------------------------------------------------------


def _job_event(kind: NotificationType):
    def handle(db: Session, resource_id: int | None, actor: User | None, details: dict) -> None:
        if resource_id is None:
            return
        job = db.get(Job, resource_id)
        if job is None:
            return
        emit(
            db,
            user_id=job.owner_id,
            type=kind,
            actor_id=_actor_id(actor),
            job_id=job.id,
            data=_job_data(job),
        )

    return handle


def _application_event(kind: NotificationType):
    def handle(db: Session, resource_id: int | None, actor: User | None, details: dict) -> None:
        if resource_id is None:
            return
        application = db.get(Application, resource_id)
        if application is None or application.job is None:
            return
        data = _application_data(application)
        resolved = kind
        if kind is NotificationType.APPLICATION_UPDATED:
            # One status per notification, the most important one first.
            changed = next((field for field in _STATUS_FIELDS if details.get(field)), None)
            if changed is not None:
                resolved = NotificationType.APPLICATION_STATUS_CHANGED
                data.update(field=changed, status=details[changed])
        emit(
            db,
            user_id=application.job.owner_id,
            type=resolved,
            actor_id=_actor_id(actor),
            job_id=application.job_id,
            application_id=application.id,
            data=data,
        )

    return handle


_INTERVIEW_STATUS_EVENTS = {
    InterviewStatus.COMPLETED.value: NotificationType.INTERVIEW_COMPLETED,
    InterviewStatus.CANCELLED.value: NotificationType.INTERVIEW_CANCELLED,
}


def _interview_event(kind: NotificationType):
    def handle(db: Session, resource_id: int | None, actor: User | None, details: dict) -> None:
        if resource_id is None:
            return
        interview = db.get(Interview, resource_id)
        if interview is None:
            return
        resolved = kind
        if kind is NotificationType.INTERVIEW_UPDATED:
            status = getattr(details.get("status"), "value", details.get("status"))
            fields = details.get("fields") or []
            if status in _INTERVIEW_STATUS_EVENTS:
                resolved = _INTERVIEW_STATUS_EVENTS[status]
            elif "scheduled_at" in fields:
                resolved = NotificationType.INTERVIEW_RESCHEDULED
        emit(
            db,
            user_id=interview.hr_id,
            type=resolved,
            actor_id=_actor_id(actor),
            application_id=interview.candidate_id,
            interview_id=interview.id,
            data=_interview_data(interview),
        )

    return handle


def _batch_started(db: Session, resource_id: int | None, actor: User | None, details: dict) -> None:
    from app.models.analysis_batch import AnalysisBatch

    if resource_id is None:
        return
    batch = db.get(AnalysisBatch, resource_id)
    if batch is None:
        return
    emit(
        db,
        user_id=batch.owner_id,
        type=NotificationType.AI_BATCH_STARTED,
        actor_id=_actor_id(actor),
        data={"total": batch.total},
    )


def _account_event(kind: NotificationType):
    """Events about the actor's own account (password, Telegram link)."""

    def handle(db: Session, resource_id: int | None, actor: User | None, details: dict) -> None:
        # Candidate accounts have no HR inbox: only an HR actor is notified.
        if actor is None:
            return
        emit(db, user_id=actor.id, type=kind, actor_id=actor.id)

    return handle


def _audit_handlers() -> dict:
    from app.services.audit import AuditAction

    return {
        AuditAction.CREATE_JOB: _job_event(NotificationType.JOB_CREATED),
        AuditAction.UPDATE_JOB: _job_event(NotificationType.JOB_UPDATED),
        AuditAction.CREATE_APPLICATION: _application_event(NotificationType.APPLICATION_CREATED),
        AuditAction.UPDATE_APPLICATION: _application_event(NotificationType.APPLICATION_UPDATED),
        AuditAction.CONVERT_TO_CANDIDATE: _application_event(NotificationType.CANDIDATE_CONVERTED),
        AuditAction.CREATE_INTERVIEW: _interview_event(NotificationType.INTERVIEW_SCHEDULED),
        AuditAction.UPDATE_INTERVIEW: _interview_event(NotificationType.INTERVIEW_UPDATED),
        AuditAction.AI_BATCH_STARTED: _batch_started,
        AuditAction.PASSWORD_CHANGE: _account_event(NotificationType.PASSWORD_CHANGED),
        AuditAction.PASSWORD_RESET: _account_event(NotificationType.PASSWORD_CHANGED),
        AuditAction.TELEGRAM_LINKED: _account_event(NotificationType.TELEGRAM_LINKED),
        AuditAction.TELEGRAM_UNLINKED: _account_event(NotificationType.TELEGRAM_UNLINKED),
    }


_AUDIT_HANDLERS: dict | None = None


def project_audit_entry(
    db: Session,
    action: str,
    *,
    resource_id: int | str | None,
    actor: User | None,
    details: dict[str, Any] | None,
) -> None:
    """Turn an audited action into the owner's notification, if it has one.

    Called by ``audit.record`` after the audit row was stored. Never raises.
    """
    global _AUDIT_HANDLERS
    if _AUDIT_HANDLERS is None:
        _AUDIT_HANDLERS = _audit_handlers()
    handler = _AUDIT_HANDLERS.get(action)
    if handler is None:
        return
    try:
        identifier = int(resource_id) if resource_id is not None else None
    except (TypeError, ValueError):
        return
    try:
        handler(db, identifier, actor, details or {})
    except Exception:  # noqa: BLE001 -- a notification must never fail the action
        logger.exception("Could not project audit action into a notification: action=%s", action)
        rollback_quietly(db)


# -- Scheduled events -----------------------------------------------------------


def scan_upcoming_interviews(db: Session, now: datetime | None = None) -> int:
    """Write "interview soon" for interviews starting within 24 hours (beat task).

    Each (interview, start time) is written once per owner: a rescheduled
    interview is a new event, a repeated scan is a no-op (unique dedupe key).
    Returns how many notifications were written.
    """
    now = _as_utc(now) if now is not None else _utcnow()
    rows = db.execute(
        select(Interview)
        .join(Application, Interview.candidate_id == Application.id)
        .join(Job, Application.job_id == Job.id)
        .where(
            Interview.status == InterviewStatus.UPCOMING,
            Interview.scheduled_at > now,
            Interview.scheduled_at <= now + UPCOMING_WINDOW,
        )
        .order_by(Interview.scheduled_at)
    ).scalars()
    written = 0
    for interview in rows:
        scheduled_at = _as_utc(interview.scheduled_at)
        inserted = db.execute(
            pg_insert(Notification)
            .values(
                user_id=interview.hr_id,
                type=NotificationType.INTERVIEW_UPCOMING.value,
                application_id=interview.candidate_id,
                interview_id=interview.id,
                data=_clean_data(_interview_data(interview)),
                dedupe_key=f"interview_upcoming:{interview.id}:{int(scheduled_at.timestamp())}",
            )
            .on_conflict_do_nothing(constraint="uq_notifications_user_dedupe_key")
            .returning(Notification.id)
        ).scalar_one_or_none()
        if inserted is not None:
            written += 1
            _remember_recipient(db, interview.hr_id)
    db.commit()
    return written


def purge_old(db: Session, now: datetime | None = None) -> int:
    """Delete notifications older than ``RETENTION`` (daily beat task)."""
    now = _as_utc(now) if now is not None else _utcnow()
    result = db.execute(delete(Notification).where(Notification.created_at < now - RETENTION))
    db.commit()
    return affected_rows(result)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _count(db: Session, stmt) -> int:
    return int(db.scalar(stmt) or 0)


def _item(row: Notification, actor_name: str | None, user_id: int) -> NotificationItem:
    is_own = row.actor_user_id is not None and row.actor_user_id == user_id
    try:
        data = NotificationData.model_validate(row.data or {})
    except ValueError:
        data = NotificationData()
    return NotificationItem(
        id=row.id,
        type=NotificationType(row.type),
        created_at=_as_utc(row.created_at),
        is_read=row.read_at is not None,
        is_own=is_own,
        actor_name=(actor_name or None) if row.actor_user_id is not None and not is_own else None,
        job_id=row.job_id,
        application_id=row.application_id,
        interview_id=row.interview_id,
        data=data,
    )


_KNOWN_TYPES = tuple(kind.value for kind in NotificationType)


def list_page(
    db: Session, user_id: int, *, before_id: int | None = None, limit: int = RECENT_LIMIT
) -> NotificationPage:
    """The user's events, newest first, older than ``before_id`` when given."""
    limit = max(1, min(limit, MAX_PAGE_LIMIT))
    stmt = (
        select(Notification, User.full_name)
        .outerjoin(User, Notification.actor_user_id == User.id)
        .where(Notification.user_id == user_id, Notification.type.in_(_KNOWN_TYPES))
        .order_by(Notification.id.desc())
        .limit(limit + 1)
    )
    if before_id is not None:
        stmt = stmt.where(Notification.id < before_id)
    rows = db.execute(stmt).all()
    return NotificationPage(
        notifications=[_item(row, actor_name, user_id) for row, actor_name in rows[:limit]],
        has_more=len(rows) > limit,
    )


def _upcoming_count(db: Session, owner_id: int | None, now: datetime) -> int:
    return _count(
        db,
        select(func.count(Interview.id))
        .select_from(Interview)
        .join(Application, Interview.candidate_id == Application.id)
        .join(Job, Application.job_id == Job.id)
        .where(
            Interview.status == InterviewStatus.UPCOMING,
            Interview.scheduled_at > now,
            Interview.scheduled_at <= now + UPCOMING_WINDOW,
            owner_filter(Interview.hr_id, owner_id),
            owner_filter(Job.owner_id, owner_id),
        ),
    )


def build_summary(
    db: Session, *, user_id: int, owner_id: int | None, now: datetime | None = None
) -> NotificationSummary:
    """Badge counts for the caller's scope plus their own inbox.

    ``owner_id`` is ``AccessScope.owner_id`` (``None`` = admin, organisation
    wide) and drives the sidebar badges, which always match what the
    Applications and Interviews pages list. The inbox is always the caller's.
    """
    now = _as_utc(now) if now is not None else _utcnow()
    new_applications_count = _count(
        db,
        select(func.count(Application.id))
        .join(Job, Application.job_id == Job.id)
        .where(
            owner_filter(Job.owner_id, owner_id),
            Application.application_status == ApplicationStatus.NEW,
        ),
    )
    unread_count = _count(
        db,
        select(func.count(Notification.id)).where(
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
            Notification.type.in_(_KNOWN_TYPES),
        ),
    )
    page = list_page(db, user_id)
    return NotificationSummary(
        new_applications_count=new_applications_count,
        upcoming_interviews_count=_upcoming_count(db, owner_id, now),
        unread_count=unread_count,
        notifications=page.notifications,
        has_more=page.has_more,
    )


# ---------------------------------------------------------------------------
# Read state
# ---------------------------------------------------------------------------


def mark_read(db: Session, user_id: int, notification_id: int) -> bool:
    """Mark one of the user's notifications read; False when it is not theirs.

    Idempotent: an already-read row keeps its first ``read_at``.
    """
    found = db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user_id)
        .values(read_at=func.coalesce(Notification.read_at, func.now()))
        .returning(Notification.id)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()
    db.commit()
    return found is not None


def mark_all_read(db: Session, user_id: int, up_to_id: int) -> int:
    """Mark the user's unread notifications up to ``up_to_id`` read; return how many.

    The bound is the newest event the user was shown, so one that arrived
    after the list was drawn stays unread.
    """
    result = db.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.read_at.is_(None),
            Notification.id <= up_to_id,
        )
        .values(read_at=func.now())
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return affected_rows(result)


def delete_read(db: Session, user_id: int) -> int:
    """Delete the user's read notifications ("Clear all"); return how many.

    Unread events are kept, so nothing the user has not seen disappears.
    """
    result = db.execute(
        delete(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_not(None))
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return affected_rows(result)
