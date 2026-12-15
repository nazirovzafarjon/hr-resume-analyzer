"""Emails that tell a candidate about news on their application.

Covers applications from the public form (guests and signed-in candidates)
and HR-uploaded CVs whose owner was already told about the application. The
emails go out for: passed the first screening, invited to an interview,
hired, rejected, and an interview scheduled / moved / cancelled / given a
new meeting link. Nothing is sent when an application arrives or AI reads it.

HR changes their mind and clicks wrong buttons, so an email never leaves at
once:

1. ``schedule_status`` / ``schedule_interview`` run inside the transaction
   that changes the application or interview. They keep at most one
   ``scheduled`` row per application (per interview), and every further change
   restarts its ``CANDIDATE_UPDATE_EMAIL_DELAY_MINUTES``. A change that leaves
   nothing to tell (HR undid it) removes the row.
2. ``send_due`` (Celery beat, every minute) works out the news from the
   *current* data and what the candidate was told last, then hands the row to
   the same delivery pipeline as the "review started" email
   (``candidate_notifications.deliver``), which checks once more before
   sending.

Limits postpone an email instead of dropping it: HR may reject a whole
vacancy in one go, and every applicant still deserves an answer.

The email never contains the meeting link: HR types it freely, and a link to
anywhere in an email from our domain would be a gift to phishers. The signed
track page shows it instead.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.application import (
    SOURCE_FORM,
    SOURCE_HR_UPLOAD,
    Application,
    ApplicationStatus,
)
from app.models.candidate_notification import (
    ATTEMPTED_STATUSES,
    KIND_INTERVIEW_UPDATE,
    KIND_REVIEW_STARTED,
    KIND_STATUS_UPDATE,
    CandidateNotification,
    NotificationStatus,
    SkipReason,
)
from app.models.interview import Interview, InterviewStatus
from app.services import candidate_notifications as base

logger = logging.getLogger(__name__)

#: Addresses the form makes up when the candidate gave none.
_PLACEHOLDER_DOMAIN = "@candidates.local"

#: How far along a status is; a candidate only hears about steps forward
#: (a rejection resets this: being reconsidered is news again).
_PROGRESS = {
    ApplicationStatus.SHORTLISTED.value: 1,
    ApplicationStatus.INTERVIEW.value: 2,
    ApplicationStatus.HIRED.value: 3,
}
_REJECTED = ApplicationStatus.REJECTED.value
_CLOSED = {ApplicationStatus.REJECTED.value, ApplicationStatus.WITHDRAWN.value}

#: An interview this close is announced without the usual delay.
_SOON = timedelta(hours=2)
#: Where a postponed email (a limit was reached) goes: an hour later.
_POSTPONE = timedelta(hours=1)
#: The provider was briefly unavailable: try again, for a day at most.
_RETRY_AFTER = timedelta(minutes=15)
_RETRY_WINDOW = timedelta(hours=24)
_RETRYABLE_PROVIDER_STATUSES = {429, 500, 502, 503, 504}
#: No single applicant gets more of these in 24 hours, whatever HR does.
MAX_PER_APPLICATION_PER_DAY = 5
#: Rows handled by one run of ``send_due``.
_BATCH = 200

#: What the candidate has heard: everything that (probably) reached them.
_TOLD_STATUSES = tuple(s for s in ATTEMPTED_STATUSES if s != NotificationStatus.FAILED.value)

INTERVIEW_SCHEDULED = "scheduled"
INTERVIEW_MOVED = "moved"
INTERVIEW_LINK = "link"
INTERVIEW_CANCELLED = "cancelled"


@dataclass(frozen=True)
class InterviewTopic:
    """What an interview email says; stored in ``topic`` as ``change|time|link``."""

    change: str
    scheduled_at: datetime
    #: Short hash of the meeting link ("-" = none): shows when it changed.
    link: str

    def encode(self) -> str:
        return f"{self.change}|{self.scheduled_at.isoformat()}|{self.link}"

    @classmethod
    def decode(cls, topic: str) -> InterviewTopic:
        change, scheduled_at, link = topic.split("|")
        return cls(change, datetime.fromisoformat(scheduled_at), link)


def _link_mark(link: str | None) -> str:
    from app.services.candidate_portal import _safe_link  # avoid an import cycle

    safe = _safe_link(link)
    return hashlib.sha256(safe.encode("utf-8")).hexdigest()[:8] if safe else "-"


def may_email(application: Application) -> bool:
    """Whether this applicant gets update emails at all.

    HR-typed (``manual``) applicants never do, and an HR-uploaded one only
    after the "review started" email: HR may have chosen not to notify them.
    """
    job = application.job
    if job is None or not job.notify_candidates:
        return False
    address = base.normalize_email(application.email)
    if not address or address.endswith(_PLACEHOLDER_DOMAIN):
        return False
    if application.source == SOURCE_HR_UPLOAD:
        return application.candidate_notified_at is not None
    return application.source == SOURCE_FORM


# ---------------------------------------------------------------------------
# What is there to tell?
# ---------------------------------------------------------------------------


def _told(
    db: Session, application_id: int, kind: str, *, interview_id: int | None = None, exclude_id: int | None = None
) -> str | None:
    """Topic of the last email of this kind the candidate got, if any."""
    query = select(CandidateNotification.topic).where(
        CandidateNotification.application_id == application_id,
        CandidateNotification.kind == kind,
        CandidateNotification.status.in_(_TOLD_STATUSES),
    )
    if interview_id is not None:
        query = query.where(CandidateNotification.interview_id == interview_id)
    if exclude_id is not None:
        query = query.where(CandidateNotification.id != exclude_id)
    return db.scalar(
        query.order_by(CandidateNotification.queued_at.desc(), CandidateNotification.id.desc()).limit(1)
    )


def _status_topic(db: Session, application: Application, exclude_id: int | None) -> str | None:
    current = ApplicationStatus(application.application_status).value
    last = _told(db, application.id, KIND_STATUS_UPDATE, exclude_id=exclude_id)
    if current == _REJECTED:
        return None if last == _REJECTED else current
    if current not in _PROGRESS:
        return None
    if last is not None and last != _REJECTED and _PROGRESS[current] <= _PROGRESS.get(last, 0):
        return None
    if current != ApplicationStatus.HIRED.value and last != _REJECTED:
        # The interview email (sent, or about to be) already says it better.
        if _told(db, application.id, KIND_INTERVIEW_UPDATE) is not None:
            return None
    if current != ApplicationStatus.HIRED.value and _has_interview_ahead(db, application.id):
        return None
    return current


def _has_interview_ahead(db: Session, application_id: int) -> bool:
    return (
        db.scalar(
            select(Interview.id)
            .where(
                Interview.candidate_id == application_id,
                Interview.status == InterviewStatus.UPCOMING,
                Interview.scheduled_at > base._utcnow(),
            )
            .limit(1)
        )
        is not None
    )


def _interview_topic(
    db: Session, application: Application, interview_id: int, exclude_id: int | None
) -> str | None:
    from app.services.telegram import notifier  # avoid an import cycle

    told = _told(
        db, application.id, KIND_INTERVIEW_UPDATE, interview_id=interview_id, exclude_id=exclude_id
    )
    last = InterviewTopic.decode(told) if told else None
    expects_it = last is not None and last.change != INTERVIEW_CANCELLED and last.scheduled_at > base._utcnow()

    interview = db.scalar(
        select(Interview).where(Interview.id == interview_id, Interview.candidate_id == application.id)
    )
    state = notifier.interview_state(interview)
    if state is None or state.status == InterviewStatus.CANCELLED:
        # Deleted, cancelled or moved to someone else.
        if last is not None and expects_it:
            return InterviewTopic(INTERVIEW_CANCELLED, last.scheduled_at, "-").encode()
        return None
    if not state.is_ahead or ApplicationStatus(application.application_status).value in _CLOSED:
        return None

    link = _link_mark(state.meeting_link)
    if last is None or not expects_it:
        change = INTERVIEW_SCHEDULED
    elif last.scheduled_at != state.scheduled_at:
        change = INTERVIEW_MOVED
    elif link not in ("-", last.link):
        change = INTERVIEW_LINK
    else:
        return None
    return InterviewTopic(change, state.scheduled_at, link).encode()


def current_topic(
    db: Session, application: Application, kind: str, interview_id: int, *, exclude_id: int | None = None
) -> str | None:
    """The news right now, or ``None`` when the candidate already knows."""
    if not may_email(application):
        return None
    if kind == KIND_STATUS_UPDATE:
        return _status_topic(db, application, exclude_id)
    return _interview_topic(db, application, interview_id, exclude_id)


# ---------------------------------------------------------------------------
# Scheduling (inside the transaction of HR's change; the caller commits)
# ---------------------------------------------------------------------------


def _schedule(
    db: Session, application: Application, kind: str, *, interview_id: int = 0, at_once: bool = False
) -> None:
    db.flush()
    if current_topic(db, application, kind, interview_id) is None:
        db.execute(
            delete(CandidateNotification)
            .where(
                CandidateNotification.application_id == application.id,
                CandidateNotification.kind == kind,
                CandidateNotification.interview_id == interview_id,
                CandidateNotification.status == NotificationStatus.SCHEDULED.value,
            )
            .execution_options(synchronize_session=False)
        )
        return
    now = base._utcnow()
    delay = timedelta(0) if at_once else timedelta(minutes=settings.CANDIDATE_UPDATE_EMAIL_DELAY_MINUTES)
    values = {
        "email": base.normalize_email(application.email),
        "language": base._form_language(application),
        "send_after": now + delay,
        "updated_at": now,
    }
    db.execute(
        insert(CandidateNotification)
        .values(
            application_id=application.id,
            job_id=application.job_id,
            owner_id=application.job.owner_id,
            kind=kind,
            interview_id=interview_id,
            status=NotificationStatus.SCHEDULED.value,
            created_at=now,
            **values,
        )
        .on_conflict_do_update(
            index_elements=["application_id", "kind", "interview_id"],
            index_where=text("status = 'scheduled'"),
            set_=values,
        )
    )


def schedule_status(db: Session, application: Application) -> None:
    """HR changed the application's status."""
    _schedule(db, application, KIND_STATUS_UPDATE)


def schedule_interview(db: Session, before, after) -> None:
    """HR created, changed or deleted an interview.

    ``before`` / ``after`` are ``notifier.InterviewState`` snapshots (``None``
    = it did not / does not exist).
    """
    if before == after:
        return
    states = [state for state in (before, after) if state is not None]
    if not any(state.is_ahead for state in states):
        return
    soon = base._utcnow() + _SOON
    at_once = any(state.is_ahead and state.scheduled_at <= soon for state in states)
    for application_id in sorted({state.application_id for state in states}):
        application = db.get(Application, application_id)
        if application is not None:
            _schedule(
                db,
                application,
                KIND_INTERVIEW_UPDATE,
                interview_id=states[0].interview_id,
                at_once=at_once,
            )


# ---------------------------------------------------------------------------
# Sending what is due (Celery beat)
# ---------------------------------------------------------------------------


def _sent_since(db: Session, since: datetime, *conditions) -> int:
    return (
        db.scalar(
            select(func.count(CandidateNotification.id)).where(
                CandidateNotification.kind != KIND_REVIEW_STARTED,
                CandidateNotification.queued_at >= since,
                CandidateNotification.status.in_(ATTEMPTED_STATUSES),
                *conditions,
            )
        )
        or 0
    )


def _limit_reached(db: Session, row: CandidateNotification) -> bool:
    since = base._utcnow() - timedelta(days=1)
    return (
        _sent_since(db, since, CandidateNotification.application_id == row.application_id)
        >= MAX_PER_APPLICATION_PER_DAY
        or _sent_since(db, since, CandidateNotification.owner_id == row.owner_id)
        >= settings.CANDIDATE_UPDATE_EMAILS_PER_HR_PER_DAY
    )


def _prepare(db: Session, row_id: int, owner_id: int) -> bool:
    """Decide about one due row; ``True`` when its email was queued."""
    # One HR user's rows are decided one at a time, so the limits are exact.
    db.execute(text("SELECT pg_advisory_xact_lock(:ns, :uid)"), {"ns": base._NOTIFY_LOCK, "uid": owner_id})
    now = base._utcnow()
    row = db.scalar(
        select(CandidateNotification)
        .where(
            CandidateNotification.id == row_id,
            CandidateNotification.status == NotificationStatus.SCHEDULED.value,
            CandidateNotification.send_after <= now,
        )
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    if row is None:  # HR changed something meanwhile, or another worker has it.
        db.commit()
        return False

    application = row.application
    topic = current_topic(db, application, row.kind, row.interview_id)
    if topic is None:
        db.delete(row)
        db.commit()
        return False
    row.topic = topic
    row.email = base.normalize_email(application.email)
    row.language = base._form_language(application)
    if base.is_suppressed(db, row.email):
        row.status = NotificationStatus.SKIPPED.value
        row.reason = SkipReason.SUPPRESSED.value
        db.commit()
        return False
    if _limit_reached(db, row):
        row.send_after = now + _POSTPONE
        db.commit()
        return False

    from app.services.outbox import record_outbox_event  # avoid an import cycle

    row.status = NotificationStatus.QUEUED.value
    row.reason = None
    row.queued_at = now
    event = record_outbox_event(db, base.EVENT_TYPE, {"notification_id": row.id})
    db.commit()
    base.publish(db, base.QueueResult(row, event))
    return True


def send_due(db: Session) -> int:
    """Queue every update email whose delay is over; returns how many."""
    due = db.execute(
        select(CandidateNotification.id, CandidateNotification.owner_id)
        .where(
            CandidateNotification.status == NotificationStatus.SCHEDULED.value,
            CandidateNotification.send_after <= base._utcnow(),
        )
        .order_by(CandidateNotification.send_after, CandidateNotification.id)
        .limit(_BATCH)
    ).all()
    db.commit()
    queued = 0
    for row_id, owner_id in due:
        try:
            queued += _prepare(db, row_id, owner_id)
        except Exception:  # noqa: BLE001 -- one bad row must not hold up the others
            logger.exception("Candidate update id=%s could not be prepared", row_id)
            db.rollback()
            _postpone_failed(db, row_id)
    return queued


def _postpone_failed(db: Session, row_id: int) -> None:
    """Move a row that raised out of the way, so it cannot block the queue."""
    row = db.get(CandidateNotification, row_id)
    if row is not None and row.status == NotificationStatus.SCHEDULED.value:
        row.send_after = base._utcnow() + _POSTPONE
        db.commit()


# ---------------------------------------------------------------------------
# Called by the delivery pipeline (``candidate_notifications``)
# ---------------------------------------------------------------------------


def refusal(db: Session, row: CandidateNotification) -> SkipReason | None:
    """Last check right before sending: is this email still right?"""
    from app.services import cv_upload  # heavy module, only needed here

    if current_topic(db, row.application, row.kind, row.interview_id, exclude_id=row.id) != row.topic:
        return SkipReason.OUTDATED
    if cv_upload.check_email_domain(row.email) in (cv_upload.EMAIL_INVALID, cv_upload.EMAIL_NO_MAIL_SERVER):
        return SkipReason.BAD_EMAIL
    return None


def retry_later(db: Session, row: CandidateNotification, status_code: int | None) -> bool:
    """Put a refused email back in line when the provider was only unavailable.

    A timeout is not retried: the provider may have accepted the email, and a
    candidate must not be rejected twice.
    """
    if status_code not in _RETRYABLE_PROVIDER_STATUSES or base._utcnow() - row.created_at > _RETRY_WINDOW:
        return False
    try:
        with db.begin_nested():
            row.status = NotificationStatus.SCHEDULED.value
            row.reason = f"provider_{status_code}"
            row.queued_at = None
            row.send_after = base._utcnow() + _RETRY_AFTER
    except IntegrityError:  # HR changed something since: the newer row tells it.
        return False
    db.commit()
    return True
