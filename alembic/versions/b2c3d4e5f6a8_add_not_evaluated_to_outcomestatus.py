"""add_not_evaluated_to_outcomestatus

Revision ID: b2c3d4e5f6a8
Revises: a1b2c3d4e5f7
Create Date: 2026-11-30 15:55:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a8"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE outcomestatus ADD VALUE IF NOT EXISTS 'NOT_EVALUATED'"
    )


def downgrade() -> None:
    # PostgreSQL does not support removing values from enums without recreating the type
    pass
