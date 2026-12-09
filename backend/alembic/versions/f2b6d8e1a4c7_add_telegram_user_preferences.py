"""telegram_user_preferences: the bot language a Telegram user picked

The bot used to follow the Telegram app language only, and Telegram has no
Uzbek interface, so many Uzbek users got the bot in Russian or English with
no way to change it. ``/language`` now stores a choice per Telegram user,
linked to an account or not, and it wins over the app language.

Idempotent like the other additive revisions.

Revision ID: f2b6d8e1a4c7
Revises: e9c5a3f7b2d4
Create Date: 2026-12-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2b6d8e1a4c7"
down_revision: Union[str, None] = "e9c5a3f7b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("telegram_user_preferences"):
        return
    op.create_table(
        "telegram_user_preferences",
        sa.Column("telegram_user_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("telegram_user_id"),
    )


def downgrade() -> None:
    op.drop_table("telegram_user_preferences")
