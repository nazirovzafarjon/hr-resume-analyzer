"""email_change_requests: a new account email waits for its emailed code

Changing the email on the profile used to apply at once and keep the account
"verified", so anyone could put someone else's address on their account
(and, through Google sign-in linking by email, prepare a takeover). The new
address now waits here until the code sent to it is entered.

Idempotent like the other additive revisions.

Revision ID: a1c3e5f7b9d2
Revises: f2b6d8e1a4c7
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1c3e5f7b9d2"
down_revision: Union[str, None] = "f2b6d8e1a4c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("email_change_requests"):
        return
    op.create_table(
        "email_change_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("candidate_account_id", sa.Integer(), nullable=True),
        sa.Column("new_email", sa.String(length=255), nullable=False),
        sa.Column("code_hash", sa.String(length=255), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(user_id IS NULL) <> (candidate_account_id IS NULL)",
            name="ck_email_change_requests_one_owner",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["candidate_account_id"], ["candidate_accounts.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
        sa.UniqueConstraint("candidate_account_id"),
    )


def downgrade() -> None:
    op.drop_table("email_change_requests")
