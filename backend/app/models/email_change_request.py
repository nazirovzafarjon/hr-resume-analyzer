"""A requested change of a signed-in account's email, waiting for its code.

An account's email is its sign-in name and the address Google sign-in links
by, so a new address is stored here first and becomes the account's email
only after the 6-digit code sent to it is entered. Until then nothing about
the account changes (see ``app.services.email_change``).

Exactly one of ``user_id`` (HR panel) and ``candidate_account_id`` (Candidate
Portal) is set; each account has at most one pending request.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EmailChangeRequest(Base):
    __tablename__ = "email_change_requests"
    __table_args__ = (
        CheckConstraint(
            "(user_id IS NULL) <> (candidate_account_id IS NULL)",
            name="ck_email_change_requests_one_owner",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=True
    )
    candidate_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("candidate_accounts.id", ondelete="CASCADE"), unique=True, nullable=True
    )
    new_email: Mapped[str] = mapped_column(String(255))
    #: bcrypt digest of the 6-digit code; the raw code is never stored.
    code_hash: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
