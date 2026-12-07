"""SQLAlchemy model for unfinished job (vacancy) drafts.

A draft is the half-filled "create a job" flow that HR chose to keep when
leaving the page (for example to set up the AI provider first). It lives in
its own table on purpose: a draft is never a ``Job``, so it can never reach
the public application link, the Telegram bot, analytics or any other place
that reads jobs. It only becomes a job through the normal create endpoint.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class JobDraft(Base):
    """One saved, unfinished job-creation flow of an HR user."""

    __tablename__ = "job_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    #: The validated ``JobDraftData`` payload (see ``app.schemas.job_draft``).
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
