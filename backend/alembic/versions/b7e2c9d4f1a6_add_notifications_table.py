"""add notifications table (HR notification inbox)

The header bell becomes a real inbox: one row per event per recipient
(created, updated, deleted and status changes of jobs, applications and
interviews, finished AI analyses and batches, new applications, interview
reminders, account security). Read state is per row (``read_at``).

The single per-user read marker this replaces, ``users.notifications_seen_at``
(added a week earlier, never deployed to production), is dropped. Its derived
events were not stored anywhere, so there is nothing to carry over.

Safe for existing data: a brand-new table plus dropping one nullable column
that no released code reads.

Revision ID: b7e2c9d4f1a6
Revises: b8e1d3f5a7c9
Create Date: 2026-12-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7e2c9d4f1a6"
down_revision: Union[str, None] = "b8e1d3f5a7c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "notifications" not in inspector.get_table_names():
        op.create_table(
            "notifications",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("type", sa.String(length=48), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), nullable=True),
            sa.Column("job_id", sa.Integer(), nullable=True),
            sa.Column("application_id", sa.Integer(), nullable=True),
            sa.Column("interview_id", sa.Integer(), nullable=True),
            sa.Column("data", sa.JSON(), nullable=True),
            sa.Column("dedupe_key", sa.String(length=120), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
                nullable=False,
            ),
            sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["job_id"], ["jobs.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["interview_id"], ["interviews.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_dedupe_key"),
        )
        op.create_index("ix_notifications_user_id_id", "notifications", ["user_id", "id"])
        op.create_index(
            "ix_notifications_user_unread",
            "notifications",
            ["user_id"],
            postgresql_where=sa.text("read_at IS NULL"),
        )
        op.create_index("ix_notifications_created_at", "notifications", ["created_at"])
        # Foreign keys with ON DELETE SET NULL: indexed so deleting a user, job,
        # application or interview does not scan the whole table.
        op.create_index("ix_notifications_actor_user_id", "notifications", ["actor_user_id"])
        op.create_index("ix_notifications_job_id", "notifications", ["job_id"])
        op.create_index("ix_notifications_application_id", "notifications", ["application_id"])
        op.create_index("ix_notifications_interview_id", "notifications", ["interview_id"])

    columns = {c["name"] for c in inspector.get_columns("users")}
    if "notifications_seen_at" in columns:
        op.drop_column("users", "notifications_seen_at")


def downgrade() -> None:
    op.add_column(
        "users", sa.Column("notifications_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_index("ix_notifications_interview_id", table_name="notifications")
    op.drop_index("ix_notifications_application_id", table_name="notifications")
    op.drop_index("ix_notifications_job_id", table_name="notifications")
    op.drop_index("ix_notifications_actor_user_id", table_name="notifications")
    op.drop_index("ix_notifications_created_at", table_name="notifications")
    op.drop_index("ix_notifications_user_unread", table_name="notifications")
    op.drop_index("ix_notifications_user_id_id", table_name="notifications")
    op.drop_table("notifications")
