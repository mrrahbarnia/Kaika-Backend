"""index gamification profile finalization

Revision ID: e6a8c2d4f013
Revises: c4e7a1b3d902
Create Date: 2026-08-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "e6a8c2d4f013"
down_revision: str | Sequence[str] | None = "c4e7a1b3d902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_gamification_profiles_finalization",
            "gamification_profiles",
            ["last_finalized_date", "user_id"],
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_gamification_profiles_finalization",
            table_name="gamification_profiles",
            postgresql_concurrently=True,
        )
