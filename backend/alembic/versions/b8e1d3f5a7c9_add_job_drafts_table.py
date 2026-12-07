"""add job_drafts table

HR can leave the create-job flow half way ("Save as draft") and resume it
later from the Jobs page. Drafts get their own table, never a status on
``jobs``, so an unfinished vacancy can never reach the public application
link, the Telegram bot or the analytics that read jobs.

Safe for existing data: one new table, nothing existing is touched.

Revision ID: b8e1d3f5a7c9
Revises: a3d5f7b9c1e4
Create Date: 2026-12-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b8e1d3f5a7c9"
down_revision: Union[str, None] = "a3d5f7b9c1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "job_drafts" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "job_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_job_drafts_owner_id", "job_drafts", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_job_drafts_owner_id", table_name="job_drafts")
    op.drop_table("job_drafts")
