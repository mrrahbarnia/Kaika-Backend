"""add progression leaderboard

Revision ID: d8f4a2b6c901
Revises: c3a8f1d2e4b6
Create Date: 2026-09-10 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d8f4a2b6c901"
down_revision: str | Sequence[str] | None = "c3a8f1d2e4b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE leaderboardkind ADD VALUE IF NOT EXISTS 'PROGRESSION'")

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
            server_default=sa.true(),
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
        "INSERT INTO ranking_progression_metrics "
        "(kind, weight_basis_points, enabled) VALUES "
        "('OVERALL_STUDY_TIME', 7000, true), "
        "('CONSISTENCY', 3000, true)"
    )
    op.execute(
        "INSERT INTO ranking_leaderboards (id, room_id, kind, enabled, created_at) "
        "SELECT gen_random_uuid(), room_id, 'PROGRESSION', true, created_at "
        "FROM ranking_rooms WHERE created_at IS NOT NULL "
        "ON CONFLICT (room_id, kind) DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM ranking_leaderboards WHERE kind = 'PROGRESSION'")
    op.drop_table("ranking_progression_metrics")
    op.execute("ALTER TYPE leaderboardkind RENAME TO leaderboardkind_with_progression")
    op.execute("CREATE TYPE leaderboardkind AS ENUM ('OVERALL_STUDY_TIME', 'CONSISTENCY')")
    op.execute(
        "ALTER TABLE ranking_leaderboards ALTER COLUMN kind "
        "TYPE leaderboardkind USING kind::text::leaderboardkind"
    )
    op.execute("DROP TYPE leaderboardkind_with_progression")
