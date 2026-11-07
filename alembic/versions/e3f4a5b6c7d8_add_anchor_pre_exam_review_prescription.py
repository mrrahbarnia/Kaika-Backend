"""add_anchor_pre_exam_review_prescription

Revision ID: e3f4a5b6c7d8
Revises: d2e3f4a5b6c7
Create Date: 2026-11-07 17:15:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3f4a5b6c7d8"
down_revision: str | Sequence[str] | None = "d2e3f4a5b6c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE prescriptiontype ADD VALUE IF NOT EXISTS 'ANCHOR_PRE_EXAM_REVIEW'"
    )


def downgrade() -> None:
    # PostgreSQL does not support removing values from enums without recreating the type
    pass
