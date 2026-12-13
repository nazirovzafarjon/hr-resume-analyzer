"""ai_analysis_runs: tokens, cost and prompt version of each AI attempt

Answers "what does one CV analysis cost us (or the HR user on their own
key)?" and lets scores be compared only between runs made with the same
prompt. Every column is nullable: older runs and providers that report no
usage simply have no value.

Idempotent like the other additive revisions.

Revision ID: b2d4f6a8c0e1
Revises: a1c3e5f7b9d2
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2d4f6a8c0e1"
down_revision: Union[str, None] = "a1c3e5f7b9d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "ai_analysis_runs"
_COLUMNS = {
    "input_tokens": sa.Integer,
    "output_tokens": sa.Integer,
    "cost_usd": lambda: sa.Numeric(14, 8),
    "prompt_version": lambda: sa.String(40),
}


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}
    for name, column_type in _COLUMNS.items():
        if name not in existing:
            op.add_column(_TABLE, sa.Column(name, column_type(), nullable=True))


def downgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(_TABLE)}
    for name in reversed(list(_COLUMNS)):
        if name in existing:
            op.drop_column(_TABLE, name)
