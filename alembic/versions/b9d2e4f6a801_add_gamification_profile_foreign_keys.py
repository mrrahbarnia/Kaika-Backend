"""add gamification profile foreign keys

Revision ID: b9d2e4f6a801
Revises: f8a9c1d2e3b4
Create Date: 2026-08-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b9d2e4f6a801"
down_revision: str | Sequence[str] | None = "f8a9c1d2e3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_PROFILE_FOREIGN_KEYS = (
    ("fk_gamification_xp_transaction_profile", "gamification_xp_transactions"),
    ("fk_gamification_daily_activity_profile", "gamification_daily_activity"),
    ("fk_gamification_achievement_profile", "gamification_achievements"),
    ("fk_gamification_rest_profile", "gamification_rests"),
    ("fk_gamification_recovery_profile", "gamification_recoveries"),
)


def upgrade() -> None:
    for constraint_name, table_name in _PROFILE_FOREIGN_KEYS:
        op.create_foreign_key(
            constraint_name,
            table_name,
            "gamification_profiles",
            ["user_id"],
            ["user_id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    for constraint_name, table_name in reversed(_PROFILE_FOREIGN_KEYS):
        op.drop_constraint(
            constraint_name,
            table_name,
            type_="foreignkey",
        )
