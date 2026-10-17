"""remove_consistency_leaderboard

Revision ID: b4f8c1d3e2a5
Revises: 9a8b7c6d5e4f
Create Date: 2026-10-17 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4f8c1d3e2a5"
down_revision: str | Sequence[str] | None = "9a8b7c6d5e4f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM ranking_leaderboards WHERE kind = 'CONSISTENCY'")
    op.drop_table("ranking_progression_metrics")
    op.execute("ALTER TYPE leaderboardkind RENAME TO leaderboardkind_old")
    op.execute(
        "CREATE TYPE leaderboardkind AS ENUM ('OVERALL_STUDY_TIME', 'PROGRESSION')"
    )
    op.execute(
        "ALTER TABLE ranking_leaderboards ALTER COLUMN kind "
        "TYPE leaderboardkind USING kind::text::leaderboardkind"
    )
    op.execute("DROP TYPE leaderboardkind_old")


def downgrade() -> None:
    op.execute("ALTER TYPE leaderboardkind RENAME TO leaderboardkind_old")
    op.execute(
        "CREATE TYPE leaderboardkind AS ENUM ('OVERALL_STUDY_TIME', 'CONSISTENCY', 'PROGRESSION')"
    )
    op.execute(
        "ALTER TABLE ranking_leaderboards ALTER COLUMN kind "
        "TYPE leaderboardkind USING kind::text::leaderboardkind"
    )
    op.execute("DROP TYPE leaderboardkind_old")

    leaderboard_kind = postgresql.ENUM(
        "OVERALL_STUDY_TIME",
        "CONSISTENCY",
        "PROGRESSION",
        name="leaderboardkind",
        create_type=False,
    )
    op.create_table(
        "ranking_progression_metrics",
        sa.Column("kind", leaderboard_kind, nullable=False),
        sa.Column("weight_basis_points", sa.Integer(), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind <> 'PROGRESSION'",
            name="ck_ranking_progression_metric_not_recursive",
        ),
        sa.CheckConstraint(
            "weight_basis_points > 0 AND weight_basis_points <= 10000",
            name="ck_ranking_progression_metric_weight",
        ),
        sa.PrimaryKeyConstraint("kind"),
    )
    op.execute(
        "INSERT INTO ranking_progression_metrics (kind, weight_basis_points, enabled) "
        "VALUES ('OVERALL_STUDY_TIME', 7000, true), ('CONSISTENCY', 3000, true)"
    )
    op.execute(
        "INSERT INTO ranking_leaderboards (id, room_id, kind, enabled, created_at) "
        "SELECT gen_random_uuid(), room_id, 'CONSISTENCY', true, created_at "
        "FROM ranking_rooms WHERE created_at IS NOT NULL "
        "ON CONFLICT (room_id, kind) DO NOTHING"
    )
