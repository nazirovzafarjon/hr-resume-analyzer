"""add source and candidate_notified_at to applications

HR can now upload a candidate's CV themselves instead of the candidate
applying through the form. Two columns tell those applications apart:

* ``source`` says how the application arrived: ``form`` (public form,
  including the Telegram mini app, which posts to the same endpoint),
  ``manual`` (HR typed name and email) or ``hr_upload`` (HR uploaded a CV).
  Rows that already exist become ``form``: the manual ones cannot be told
  apart after the fact, and nothing treats ``form`` rows specially.
* ``candidate_notified_at`` is when the candidate was told about an
  application HR created for them. It stays empty until candidate emails
  ship, so every HR upload shows "candidate not notified".

Revision ID: d8b4f2a6c3e1
Revises: c4e8a2f6b1d3
Create Date: 2026-12-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8b4f2a6c3e1"
down_revision: Union[str, None] = "c4e8a2f6b1d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("applications")}


def upgrade() -> None:
    # Idempotent, like the other additive revisions: a schema that already
    # has the columns (created from the models, then stamped) is left alone.
    existing = _columns()
    if "source" not in existing:
        op.add_column(
            "applications",
            sa.Column("source", sa.String(length=20), nullable=False, server_default="form"),
        )
    if "candidate_notified_at" not in existing:
        op.add_column(
            "applications",
            sa.Column("candidate_notified_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    existing = _columns()
    if "candidate_notified_at" in existing:
        op.drop_column("applications", "candidate_notified_at")
    if "source" in existing:
        op.drop_column("applications", "source")
