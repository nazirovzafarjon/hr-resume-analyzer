"""CRUD operations for job drafts.

Contains only database access. Every lookup takes the owner's id, so a draft
of another user is indistinguishable from a missing one.
"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.job_draft import JobDraft


def list_drafts(db: Session, owner_id: int) -> list[JobDraft]:
    """Return the owner's drafts, most recently saved first."""
    return list(
        db.scalars(
            select(JobDraft)
            .where(JobDraft.owner_id == owner_id)
            .order_by(JobDraft.updated_at.desc(), JobDraft.id.desc())
        )
    )


def count_drafts(db: Session, owner_id: int) -> int:
    """Return how many drafts the owner keeps."""
    return db.scalar(
        select(func.count()).select_from(JobDraft).where(JobDraft.owner_id == owner_id)
    ) or 0


def get_owned_draft(db: Session, draft_id: int, owner_id: int) -> JobDraft | None:
    """Return the draft when it belongs to ``owner_id``, else ``None``."""
    return db.scalar(
        select(JobDraft).where(JobDraft.id == draft_id, JobDraft.owner_id == owner_id)
    )


def create_draft(db: Session, owner_id: int, data: dict[str, Any]) -> JobDraft:
    """Store a new draft for the owner."""
    draft = JobDraft(owner_id=owner_id, data=data)
    db.add(draft)
    db.commit()
    db.refresh(draft)
    return draft


def update_draft(db: Session, draft: JobDraft, data: dict[str, Any]) -> JobDraft:
    """Replace the draft's saved state.

    ``updated_at`` is bumped explicitly: saving unchanged data still means
    "I worked on this now", so the draft moves to the top of the list.
    """
    draft.data = data
    draft.updated_at = func.now()
    db.commit()
    db.refresh(draft)
    return draft


def delete_draft(db: Session, draft: JobDraft) -> None:
    """Delete the draft."""
    db.delete(draft)
    db.commit()
