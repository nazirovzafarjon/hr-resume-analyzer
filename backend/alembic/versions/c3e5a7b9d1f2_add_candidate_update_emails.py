"""emails about news on an application (shortlisted, interview, hired, rejected)

* ``candidate_notifications`` now holds several emails per application, so
  the (application, kind) constraint becomes two partial unique indexes: one
  "review started" email, and one waiting email per application + interview.
* New columns: ``interview_id`` (0 = none), ``topic`` (what the email says)
  and ``send_after`` (HR can undo the change until then).
* ``jobs.notify_candidates``: HR can switch these emails off per vacancy.

Idempotent like the other additive revisions.

Revision ID: c3e5a7b9d1f2
Revises: b2d4f6a8c0e1
Create Date: 2026-12-15
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3e5a7b9d1f2"
down_revision: Union[str, None] = "b2d4f6a8c0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "candidate_notifications"
_OLD_UNIQUE = "uq_candidate_notifications_application_kind"


def _columns(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    columns = _columns(_TABLE)
    if "interview_id" not in columns:
        op.add_column(
            _TABLE, sa.Column("interview_id", sa.Integer(), nullable=False, server_default="0")
        )
    if "topic" not in columns:
        op.add_column(_TABLE, sa.Column("topic", sa.String(length=80), nullable=True))
    if "send_after" not in columns:
        op.add_column(_TABLE, sa.Column("send_after", sa.DateTime(timezone=True), nullable=True))

    op.execute(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS {_OLD_UNIQUE}")
    op.create_index(
        "uq_candidate_notifications_review_started",
        _TABLE,
        ["application_id"],
        unique=True,
        postgresql_where=sa.text("kind = 'review_started'"),
        if_not_exists=True,
    )
    op.create_index(
        "uq_candidate_notifications_scheduled",
        _TABLE,
        ["application_id", "kind", "interview_id"],
        unique=True,
        postgresql_where=sa.text("status = 'scheduled'"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_candidate_notifications_due",
        _TABLE,
        ["send_after"],
        postgresql_where=sa.text("status = 'scheduled'"),
        if_not_exists=True,
    )

    if "notify_candidates" not in _columns("jobs"):
        op.add_column(
            "jobs",
            sa.Column("notify_candidates", sa.Boolean(), nullable=False, server_default=sa.true()),
        )


def downgrade() -> None:
    if "notify_candidates" in _columns("jobs"):
        op.drop_column("jobs", "notify_candidates")
    # The old constraint allows one row per (application, kind): the update
    # emails did not exist before this revision.
    op.execute(f"DELETE FROM {_TABLE} WHERE kind <> 'review_started'")
    for index in (
        "ix_candidate_notifications_due",
        "uq_candidate_notifications_scheduled",
        "uq_candidate_notifications_review_started",
    ):
        op.drop_index(index, table_name=_TABLE, if_exists=True)
    op.create_unique_constraint(_OLD_UNIQUE, _TABLE, ["application_id", "kind"])
    columns = _columns(_TABLE)
    for column in ("send_after", "topic", "interview_id"):
        if column in columns:
            op.drop_column(_TABLE, column)
