"""add processing and failed to exam analysis status

Revision ID: c1e3a5f7b902
Revises: b2c4d6e8f0a1
Create Date: 2026-09-30 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

revision: str = "c1e3a5f7b902"
down_revision: str | Sequence[str] | None = "b2c4d6e8f0a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE examanalysisstatus ADD VALUE IF NOT EXISTS 'PROCESSING'")
    op.execute("ALTER TYPE examanalysisstatus ADD VALUE IF NOT EXISTS 'FAILED'")
    op.drop_constraint(
        "ck_exam_analyses_lifecycle",
        "exam_analyses",
        type_="check",
    )
    op.create_check_constraint(
        "ck_exam_analyses_lifecycle",
        "exam_analyses",
        "(status IN ('DRAFT', 'PROCESSING', 'FAILED') AND completed_at IS NULL) OR "
        "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_exam_analyses_lifecycle",
        "exam_analyses",
        type_="check",
    )
    op.create_check_constraint(
        "ck_exam_analyses_lifecycle",
        "exam_analyses",
        "(status = 'DRAFT' AND completed_at IS NULL) OR "
        "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
    )
    # Note: PostgreSQL does not support ALTER TYPE ... DROP VALUE without recreating the enum type.
