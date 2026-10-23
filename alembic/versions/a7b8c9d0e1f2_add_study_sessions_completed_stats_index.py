"""add_study_sessions_completed_stats_index

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-10-23 13:35:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: str | Sequence[str] | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_study_sessions_completed_stats",
        "study_sessions_v2",
        ["user_id", "started_at"],
        unique=False,
        postgresql_include=["completed_at"],
        postgresql_where=sa.text("status = 'COMPLETED'"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_study_sessions_completed_stats",
        table_name="study_sessions_v2",
        postgresql_where=sa.text("status = 'COMPLETED'"),
    )
