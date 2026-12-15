"""Emails YolLab sends a candidate about an application.

* ``review_started``: HR uploaded the candidate's CV, so the candidate never
  filled in a form and is told once that the review started (one row per
  application; the CRM shows it to HR next to the application).
* ``status_update`` / ``interview_update``: news on an application, sent a
  while after HR's change (``services.candidate_updates``). One row per email,
  and at most one waiting (``scheduled``) row per application and interview.

``candidate_email_optouts`` is the suppression list: addresses that said
"not me" or "stop", bounced or complained. Nothing in this module is ever
sent to such an address again. It covers only these application emails, not
the emails a person asks for themself (sign-up, password reset).
"""

import enum
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from typing import TYPE_CHECKING

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.application import Application


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


#: "HR started reviewing your CV" (HR uploads only).
KIND_REVIEW_STARTED = "review_started"
#: Shortlisted, invited to an interview, hired or rejected.
KIND_STATUS_UPDATE = "status_update"
#: An interview was scheduled, moved, cancelled or got a new meeting link.
KIND_INTERVIEW_UPDATE = "interview_update"


class NotificationStatus(str, enum.Enum):
    """Where one candidate email stands (stored as its value)."""

    #: Waiting until ``send_after``: HR may still change their mind.
    SCHEDULED = "scheduled"
    #: Waiting in the outbox / Celery queue.
    QUEUED = "queued"
    #: A worker claimed it and is handing it to the provider.
    SENDING = "sending"
    #: The email provider accepted it.
    SENT = "sent"
    #: The provider reported delivery (webhook).
    DELIVERED = "delivered"
    #: The address does not work (webhook, permanent bounce).
    BOUNCED = "bounced"
    #: The recipient marked it as spam (webhook).
    COMPLAINED = "complained"
    #: Sending failed (provider refused it, or email is not configured).
    FAILED = "failed"
    #: Not sent; ``reason`` says why (see ``SkipReason``).
    SKIPPED = "skipped"
    #: The recipient said this is not them: HR has the wrong address.
    NOT_ME = "not_me"
    #: The recipient asked for no more emails.
    OPTED_OUT = "opted_out"


class SkipReason(str, enum.Enum):
    """Why a notification was not sent."""

    #: The address is on the suppression list.
    SUPPRESSED = "suppressed"
    #: The email domain does not exist or takes no mail.
    BAD_EMAIL = "bad_email"
    #: HR reached the daily limit of candidate emails.
    DAILY_LIMIT = "daily_limit"
    #: This address was already told about this vacancy.
    DUPLICATE = "duplicate"
    #: HR changed the application again before the email left.
    OUTDATED = "outdated"


#: Statuses that mean "this address heard about this vacancy" (dedupe).
NOTIFIED_STATUSES = (
    NotificationStatus.QUEUED.value,
    NotificationStatus.SENDING.value,
    NotificationStatus.SENT.value,
    NotificationStatus.DELIVERED.value,
)
#: Statuses that count towards HR's daily limit (an email was attempted).
ATTEMPTED_STATUSES = (
    *NOTIFIED_STATUSES,
    NotificationStatus.BOUNCED.value,
    NotificationStatus.COMPLAINED.value,
    NotificationStatus.FAILED.value,
    NotificationStatus.NOT_ME.value,
    NotificationStatus.OPTED_OUT.value,
)


class OptOutReason(str, enum.Enum):
    OPT_OUT = "opt_out"
    NOT_ME = "not_me"
    BOUNCED = "bounced"
    COMPLAINED = "complained"


class CandidateNotification(Base):
    __tablename__ = "candidate_notifications"
    __table_args__ = (
        Index(
            "uq_candidate_notifications_review_started",
            "application_id",
            unique=True,
            postgresql_where=text("kind = 'review_started'"),
        ),
        Index(
            "uq_candidate_notifications_scheduled",
            "application_id",
            "kind",
            "interview_id",
            unique=True,
            postgresql_where=text("status = 'scheduled'"),
        ),
        Index(
            "ix_candidate_notifications_due",
            "send_after",
            postgresql_where=text("status = 'scheduled'"),
        ),
        Index("ix_candidate_notifications_owner_queued", "owner_id", "queued_at"),
        Index("ix_candidate_notifications_job_email", "job_id", "email"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    #: HR user who sent it (the job owner): the daily limit is counted per user.
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32), default=KIND_REVIEW_STARTED)
    #: Interview an ``interview_update`` is about (0 = none). Not a foreign
    #: key: the "cancelled" email outlives a deleted interview.
    interview_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: What an update email says, fixed when it is queued (the status, or
    #: ``candidate_updates.InterviewTopic``).
    topic: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: When a ``scheduled`` email may leave.
    send_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Lower-cased address the email goes to.
    email: Mapped[str] = mapped_column(String(255))
    #: uz | kiril | ru | en (the vacancy form's language).
    language: Mapped[str] = mapped_column(String(8), default="uz")
    status: Mapped[str] = mapped_column(String(20), default=NotificationStatus.QUEUED.value)
    #: ``SkipReason`` value, or a short safe failure note.
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), onupdate=_utcnow
    )

    application: Mapped["Application"] = relationship(  # noqa: F821
        back_populates="candidate_notifications"
    )


class CandidateEmailOptOut(Base):
    __tablename__ = "candidate_email_optouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Lower-cased address.
    email: Mapped[str] = mapped_column(String(255), unique=True)
    reason: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now()
    )
