"""add exam analysis counselor read timestamp

Revision ID: a5c7e9f1b324
Revises: f4b6d8e0a213
Create Date: 2026-10-03 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a5c7e9f1b324"
down_revision: str | Sequence[str] | None = "f4b6d8e0a213"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "exam_analyses",
        sa.Column("counselor_read_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("exam_analyses", "counselor_read_at")
