"""In-app notifications for the HR panel: sidebar badges and the header bell.

There is no notification table. Every event is derived on read from rows the
product already keeps, so nothing extra is written when something happens and
the bell can never drift from the real data:

* ``new_application``: an application created for a job in scope
  (``applications.created_at``, set by the server, never by the client);
* ``ai_analysis_completed``: a successful AI screening of one of those
  applications (``ai_analysis_runs``: one row per finished attempt);
* ``interview_upcoming``: an upcoming interview that starts within 24 hours.
  It happens when the interview enters that window, or when it was scheduled
  if that was later.

The scope is the HR endpoints' ``AccessScope``: an HR user sees the events of
their own jobs (interviews are checked against both ``interviews.hr_id`` and
the job owner, as in ``crud.interview``), an admin session the whole
organisation's. The badges therefore always match what the Applications and
Interviews pages list.

Read state is one timestamp per user, ``users.notifications_seen_at``: an
event is unread when it happened after it. Two rules keep that reliable:

* The client never sends its own clock. It echoes the ``as_of`` of the summary
  it showed, which the server sets ``SEEN_SAFETY_MARGIN`` behind its own clock.
  A row stamped just before a summary's queries but committed just after them
  was not in that list, so it must not be marked read along with it.
* The marker only moves forward: one ``UPDATE ... SET x = GREATEST(x, :t)`` on
  the caller's own row. Repeated, late or replayed requests change nothing and
  can neither unread old events nor skip future ones.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.crud.query_utils import owner_filter
from app.models.ai_analysis_run import AIAnalysisRun
from app.models.application import Application, ApplicationStatus
from app.models.interview import Interview, InterviewStatus
from app.models.job import Job
from app.models.user import User
from app.schemas.notifications import NotificationItem, NotificationSummary, NotificationType
from app.services.ai.monitoring import KIND_APPLICATION, STATUS_COMPLETED

#: How far back the bell looks. Older events are neither listed nor counted as
#: unread; the Applications badge still counts every unreviewed application.
LOOKBACK = timedelta(days=14)
#: Most events one summary lists, newest first.
RECENT_LIMIT = 20
#: An interview is "upcoming" when it starts within this window (the same 24h
#: the Telegram reminder uses).
UPCOMING_WINDOW = timedelta(hours=24)
#: How far behind the server clock ``as_of`` is set (see the module docstring).
SEEN_SAFETY_MARGIN = timedelta(seconds=5)

#: Tie-break for events at the same instant, so the order is deterministic.
_TYPE_RANK = {
    NotificationType.INTERVIEW_UPCOMING: 2,
    NotificationType.AI_ANALYSIS_COMPLETED: 1,
    NotificationType.NEW_APPLICATION: 0,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """Timezone-aware UTC (naive values are treated as UTC, as elsewhere)."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _count(db: Session, stmt) -> int:
    return int(db.scalar(stmt) or 0)


def _ai_score(score: float | None) -> int | None:
    if score is None:
        return None
    return max(0, min(100, round(score)))


def _new_application_events(
    db: Session, owner_id: int | None, since: datetime, seen_at: datetime | None
) -> list[NotificationItem]:
    rows = db.execute(
        select(Application.id, Application.name, Application.created_at, Job.position)
        .join(Job, Application.job_id == Job.id)
        .where(owner_filter(Job.owner_id, owner_id), Application.created_at > since)
        .order_by(Application.created_at.desc(), Application.id.desc())
        .limit(RECENT_LIMIT)
    ).all()
    items = []
    for application_id, name, created_at, position in rows:
        occurred_at = _as_utc(created_at)
        items.append(
            NotificationItem(
                id=f"{NotificationType.NEW_APPLICATION.value}:{application_id}",
                type=NotificationType.NEW_APPLICATION,
                occurred_at=occurred_at,
                is_read=seen_at is not None and occurred_at <= seen_at,
                application_id=application_id,
                candidate_name=name or "",
                position=position or "",
            )
        )
    return items


def _analysis_filters(owner_id: int | None) -> tuple:
    return (
        AIAnalysisRun.kind == KIND_APPLICATION,
        AIAnalysisRun.status == STATUS_COMPLETED,
        owner_filter(Job.owner_id, owner_id),
    )


def _analysis_events(
    db: Session, owner_id: int | None, since: datetime, seen_at: datetime | None
) -> list[NotificationItem]:
    # Joined through the application to its job: access follows the job's
    # current owner, never the run's own (historical) owner_id column.
    rows = db.execute(
        select(
            AIAnalysisRun.id,
            AIAnalysisRun.created_at,
            AIAnalysisRun.score,
            Application.id,
            Application.name,
            Job.position,
        )
        .join(Application, AIAnalysisRun.application_id == Application.id)
        .join(Job, Application.job_id == Job.id)
        .where(*_analysis_filters(owner_id), AIAnalysisRun.created_at > since)
        .order_by(AIAnalysisRun.created_at.desc(), AIAnalysisRun.id.desc())
        .limit(RECENT_LIMIT)
    ).all()
    items = []
    for run_id, created_at, score, application_id, name, position in rows:
        occurred_at = _as_utc(created_at)
        items.append(
            NotificationItem(
                id=f"{NotificationType.AI_ANALYSIS_COMPLETED.value}:{run_id}",
                type=NotificationType.AI_ANALYSIS_COMPLETED,
                occurred_at=occurred_at,
                is_read=seen_at is not None and occurred_at <= seen_at,
                application_id=application_id,
                candidate_name=name or "",
                position=position or "",
                ai_score=_ai_score(score),
            )
        )
    return items


def _upcoming_filters(owner_id: int | None, now: datetime) -> tuple:
    return (
        Interview.status == InterviewStatus.UPCOMING,
        Interview.scheduled_at > now,
        Interview.scheduled_at <= now + UPCOMING_WINDOW,
        owner_filter(Interview.hr_id, owner_id),
        owner_filter(Job.owner_id, owner_id),
    )


def _upcoming_query(columns, owner_id: int | None, now: datetime):
    return (
        select(*columns)
        .select_from(Interview)
        .join(Application, Interview.candidate_id == Application.id)
        .join(Job, Application.job_id == Job.id)
        .where(*_upcoming_filters(owner_id, now))
    )


def _interview_event_time():
    """SQL: when an upcoming interview became an event (see the module docstring)."""
    return func.greatest(Interview.scheduled_at - UPCOMING_WINDOW, Interview.created_at)


def _interview_events(
    db: Session, owner_id: int | None, now: datetime, seen_at: datetime | None
) -> list[NotificationItem]:
    rows = db.execute(
        _upcoming_query(
            (
                Interview.id,
                Interview.scheduled_at,
                Interview.created_at,
                Application.id,
                Application.name,
                Job.position,
            ),
            owner_id,
            now,
        )
        .order_by(_interview_event_time().desc(), Interview.id.desc())
        .limit(RECENT_LIMIT)
    ).all()
    items = []
    for interview_id, scheduled_at, created_at, application_id, name, position in rows:
        scheduled_at = _as_utc(scheduled_at)
        occurred_at = max(scheduled_at - UPCOMING_WINDOW, _as_utc(created_at))
        items.append(
            NotificationItem(
                # The start time is part of the id: a rescheduled interview is
                # a new event, not the old one changing under the user.
                id=f"{NotificationType.INTERVIEW_UPCOMING.value}:{interview_id}:{int(scheduled_at.timestamp())}",
                type=NotificationType.INTERVIEW_UPCOMING,
                occurred_at=occurred_at,
                is_read=seen_at is not None and occurred_at <= seen_at,
                application_id=application_id,
                interview_id=interview_id,
                candidate_name=name or "",
                position=position or "",
                scheduled_at=scheduled_at,
            )
        )
    return items


def _unread_count(db: Session, owner_id: int | None, now: datetime, unread_since: datetime) -> int:
    """Events in the look-back window that happened after the read marker."""
    applications = _count(
        db,
        select(func.count(Application.id))
        .join(Job, Application.job_id == Job.id)
        .where(owner_filter(Job.owner_id, owner_id), Application.created_at > unread_since),
    )
    analyses = _count(
        db,
        select(func.count(AIAnalysisRun.id))
        .join(Application, AIAnalysisRun.application_id == Application.id)
        .join(Job, Application.job_id == Job.id)
        .where(*_analysis_filters(owner_id), AIAnalysisRun.created_at > unread_since),
    )
    interviews = _count(
        db,
        _upcoming_query((func.count(Interview.id),), owner_id, now).where(
            _interview_event_time() > unread_since
        ),
    )
    return applications + analyses + interviews


def build_summary(
    db: Session,
    *,
    owner_id: int | None,
    seen_at: datetime | None,
    now: datetime | None = None,
) -> NotificationSummary:
    """Badge counts, unread count and recent events for one scope.

    ``owner_id`` is ``AccessScope.owner_id`` (``None`` = admin, organisation
    wide); ``seen_at`` is the caller's ``notifications_seen_at``.
    """
    now = _as_utc(now) if now is not None else _utcnow()
    seen_at = _as_utc(seen_at) if seen_at is not None else None
    since = now - LOOKBACK
    # Never opened (or opened long ago): everything in the window is unread.
    unread_since = max(seen_at, since) if seen_at is not None else since

    new_applications_count = _count(
        db,
        select(func.count(Application.id))
        .join(Job, Application.job_id == Job.id)
        .where(
            owner_filter(Job.owner_id, owner_id),
            Application.application_status == ApplicationStatus.NEW,
        ),
    )
    upcoming_interviews_count = _count(
        db, _upcoming_query((func.count(Interview.id),), owner_id, now)
    )

    events = (
        _new_application_events(db, owner_id, since, seen_at)
        + _analysis_events(db, owner_id, since, seen_at)
        + _interview_events(db, owner_id, now, seen_at)
    )
    events.sort(
        key=lambda item: (
            item.occurred_at,
            _TYPE_RANK[item.type],
            item.interview_id or 0,
            item.application_id,
            item.id,
        ),
        reverse=True,
    )

    return NotificationSummary(
        new_applications_count=new_applications_count,
        upcoming_interviews_count=upcoming_interviews_count,
        unread_count=_unread_count(db, owner_id, now, unread_since),
        as_of=now - SEEN_SAFETY_MARGIN,
        notifications=events[:RECENT_LIMIT],
    )


def mark_seen(
    db: Session, user_id: int, seen_until: datetime, *, now: datetime | None = None
) -> datetime | None:
    """Move ``user_id``'s read marker forward to ``seen_until``; return the stored value.

    ``seen_until`` is capped at the server clock minus ``SEEN_SAFETY_MARGIN``
    (a client cannot mark events that are still settling, or future ones, as
    read) and only ever raises the marker. The update touches the caller's own
    row only and commits; on failure nothing is stored and the error reaches
    the caller, so the client never sees a false success.
    """
    now = _as_utc(now) if now is not None else _utcnow()
    marker = min(_as_utc(seen_until), now - SEEN_SAFETY_MARGIN)
    stored = db.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            notifications_seen_at=func.greatest(
                func.coalesce(User.notifications_seen_at, marker), marker
            )
        )
        .returning(User.notifications_seen_at)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()
    db.commit()
    return _as_utc(stored) if stored is not None else None
