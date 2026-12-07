"""SQLAlchemy model for the HR panel's notification inbox.

One row per event for one recipient: something happened to one of their jobs,
applications or interviews (by them, by an administrator, by a candidate or by
the system), or to their own account. Rows are written by
``app.services.notifications`` and read only by their recipient.

``data`` is a small display snapshot (candidate name, vacancy title, new
status, score...), never document contents or credentials. Because it is a
snapshot, an event still reads correctly after the record it is about was
renamed or deleted; the record links are ``ON DELETE SET NULL`` so a deleted
record simply stops being a link.
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _utcnow() -> datetime:
    """Return the current UTC wall-clock time (timezone-aware)."""
    return datetime.now(timezone.utc)


class Notification(Base):
    """One event in one user's notification inbox."""

    __tablename__ = "notifications"
    __table_args__ = (
        # The feed: a user's newest rows first (keyset pagination on id).
        Index("ix_notifications_user_id_id", "user_id", "id"),
        # The badge: a user's unread rows only.
        Index(
            "ix_notifications_user_unread",
            "user_id",
            postgresql_where=text("read_at IS NULL"),
        ),
        # Scheduled events (interview reminders) are written at most once.
        UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_dedupe_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    #: Recipient. Their inbox goes with their account.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    #: ``NotificationType`` value (a string column, so a new kind needs no migration).
    type: Mapped[str] = mapped_column(String(48))
    #: Who did it; NULL for the system or a candidate.
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True, index=True
    )
    interview_id: Mapped[int | None] = mapped_column(
        ForeignKey("interviews.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: Display snapshot, allow-listed and size-limited by the service.
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, server_default=func.now(), index=True
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
