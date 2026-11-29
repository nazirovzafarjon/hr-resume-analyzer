"""add the language of an application form

HR now chooses the language of the public application form before the AI
writes its questions, and the public page opens in that language for
candidates who have not picked one themselves.

Safe for existing data: one nullable column, existing forms keep NULL (the
page then follows the visitor's own language, as before).

Revision ID: c2d4e6f8a1b3
Revises: b5c8d1e4f7a2
Create Date: 2026-11-29
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c2d4e6f8a1b3"
down_revision: Union[str, None] = "b5c8d1e4f7a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("application_forms")}
    if "language" not in columns:
        op.add_column(
            "application_forms",
            sa.Column("language", sa.String(length=8), nullable=True),
        )


def downgrade() -> None:
    op.drop_column("application_forms", "language")
