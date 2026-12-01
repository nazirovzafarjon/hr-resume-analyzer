"""add notifications_seen_at to users

The HR panel's notification bell marks events as read with one timestamp per
user instead of a notification table: an event is unread when it happened
after ``users.notifications_seen_at`` (see ``app.services.notifications``).

Safe for existing data: one nullable column. Existing accounts keep NULL,
which means "never opened the bell"; nothing is rewritten.

Revision ID: a3d5f7b9c1e4
Revises: c2d4e6f8a1b3
Create Date: 2026-12-01
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a3d5f7b9c1e4"
down_revision: Union[str, None] = "c2d4e6f8a1b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "notifications_seen_at" not in columns:
        op.add_column(
            "users",
            sa.Column("notifications_seen_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("users", "notifications_seen_at")
