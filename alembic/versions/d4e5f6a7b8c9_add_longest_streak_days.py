"""add_longest_streak_days

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-10-21 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "gamification_profiles",
        sa.Column(
            "longest_streak_days",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.execute("UPDATE gamification_profiles SET longest_streak_days = streak_days")
    op.create_check_constraint(
        "ck_gamification_longest_streak_nonnegative",
        "gamification_profiles",
        "longest_streak_days >= 0",
    )
    op.create_check_constraint(
        "ck_gamification_longest_streak_ge_current",
        "gamification_profiles",
        "longest_streak_days >= streak_days",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_gamification_longest_streak_ge_current",
        "gamification_profiles",
        type_="check",
    )
    op.drop_constraint(
        "ck_gamification_longest_streak_nonnegative",
        "gamification_profiles",
        type_="check",
    )
    op.drop_column("gamification_profiles", "longest_streak_days")
