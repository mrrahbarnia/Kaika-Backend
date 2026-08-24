"""rename gamification recovery deadline columns

Revision ID: c4e7a1b3d902
Revises: b9d2e4f6a801
Create Date: 2026-08-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c4e7a1b3d902"
down_revision: str | Sequence[str] | None = "b9d2e4f6a801"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "gamification_recoveries",
        "accept_by",
        new_column_name="acceptance_deadline",
    )
    op.alter_column(
        "gamification_recoveries",
        "complete_by",
        new_column_name="completion_deadline",
    )


def downgrade() -> None:
    op.alter_column(
        "gamification_recoveries",
        "completion_deadline",
        new_column_name="complete_by",
    )
    op.alter_column(
        "gamification_recoveries",
        "acceptance_deadline",
        new_column_name="accept_by",
    )
