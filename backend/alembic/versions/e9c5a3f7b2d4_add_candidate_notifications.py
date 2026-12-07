"""candidate notification emails, their suppression list, hide-company setting

* ``candidate_notifications``: one row per (application, kind) recording the
  email YolLab sent a candidate whose CV HR uploaded (queued, sent,
  delivered, bounced, skipped and why, "not me", opted out).
* ``candidate_email_optouts``: addresses that must not get these emails again
  (opted out, "not me", bounced, complained).
* ``jobs.hide_company_in_emails``: the email says "a company" instead of the
  company name. Existing vacancies show the name, as before.

Idempotent like the other additive revisions.

Revision ID: e9c5a3f7b2d4
Revises: d8b4f2a6c3e1
Create Date: 2026-12-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e9c5a3f7b2d4"
down_revision: Union[str, None] = "d8b4f2a6c3e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _inspector():
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    inspector = _inspector()
    tables = set(inspector.get_table_names())

    if "candidate_notifications" not in tables:
        op.create_table(
            "candidate_notifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "application_id",
                sa.Integer(),
                sa.ForeignKey("applications.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "job_id", sa.Integer(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
            ),
            sa.Column(
                "owner_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("kind", sa.String(length=32), nullable=False),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("language", sa.String(length=8), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("reason", sa.String(length=64), nullable=True),
            sa.Column("provider_message_id", sa.String(length=128), nullable=True),
            sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
            sa.UniqueConstraint(
                "application_id", "kind", name="uq_candidate_notifications_application_kind"
            ),
        )
        op.create_index(
            "ix_candidate_notifications_application_id", "candidate_notifications", ["application_id"]
        )
        op.create_index(
            "ix_candidate_notifications_owner_queued",
            "candidate_notifications",
            ["owner_id", "queued_at"],
        )
        op.create_index(
            "ix_candidate_notifications_job_email", "candidate_notifications", ["job_id", "email"]
        )
        op.create_index(
            "ix_candidate_notifications_provider_message_id",
            "candidate_notifications",
            ["provider_message_id"],
        )

    if "candidate_email_optouts" not in tables:
        op.create_table(
            "candidate_email_optouts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(length=255), nullable=False, unique=True),
            sa.Column("reason", sa.String(length=20), nullable=False),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
            ),
        )

    job_columns = {column["name"] for column in inspector.get_columns("jobs")}
    if "hide_company_in_emails" not in job_columns:
        op.add_column(
            "jobs",
            sa.Column(
                "hide_company_in_emails",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )


def downgrade() -> None:
    inspector = _inspector()
    tables = set(inspector.get_table_names())
    if "hide_company_in_emails" in {column["name"] for column in inspector.get_columns("jobs")}:
        op.drop_column("jobs", "hide_company_in_emails")
    if "candidate_email_optouts" in tables:
        op.drop_table("candidate_email_optouts")
    if "candidate_notifications" in tables:
        op.drop_table("candidate_notifications")
