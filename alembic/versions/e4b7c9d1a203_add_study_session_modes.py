"""add study session modes and stale lifecycle

Revision ID: e4b7c9d1a203
Revises: d8f4a2b6c901
Create Date: 2026-09-12 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e4b7c9d1a203"
down_revision: str | Sequence[str] | None = "d8f4a2b6c901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE studysessionstatus ADD VALUE IF NOT EXISTS 'STALE'")

    session_mode = postgresql.ENUM(
        "TIMER", "OPEN_ENDED", name="studysessionmode", create_type=False
    )
    session_mode.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "study_sessions_v2",
        sa.Column("mode", session_mode, nullable=True),
    )
    op.add_column(
        "study_sessions_v2",
        sa.Column("planned_duration_minutes", sa.Integer(), nullable=True),
    )
    op.add_column(
        "study_sessions_v2",
        sa.Column("staled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute("UPDATE study_sessions_v2 SET mode = 'OPEN_ENDED'")
    op.alter_column("study_sessions_v2", "mode", nullable=False)

    op.drop_constraint(
        "ck_study_session_lifecycle", "study_sessions_v2", type_="check"
    )
    op.create_check_constraint(
        "ck_study_session_lifecycle",
        "study_sessions_v2",
        "(status = 'ACTIVE' AND completed_at IS NULL AND staled_at IS NULL) OR "
        "(status = 'COMPLETED' AND completed_at IS NOT NULL AND staled_at IS NULL) OR "
        "(status = 'STALE' AND completed_at IS NULL AND staled_at IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_study_session_timing",
        "study_sessions_v2",
        "(mode = 'TIMER' AND planned_duration_minutes IS NOT NULL "
        "AND planned_duration_minutes > 0) OR "
        "(mode = 'OPEN_ENDED' AND planned_duration_minutes IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_study_session_timing", "study_sessions_v2", type_="check")
    op.drop_constraint(
        "ck_study_session_lifecycle", "study_sessions_v2", type_="check"
    )
    op.execute("DELETE FROM study_sessions_v2 WHERE status = 'STALE'")
    op.drop_index("uq_study_active_session_per_user", table_name="study_sessions_v2")
    op.drop_index("ix_study_active_session_room_user", table_name="study_sessions_v2")
    op.drop_index(
        "ix_study_completed_planned_block_duration",
        table_name="study_sessions_v2",
    )
    op.execute("ALTER TYPE studysessionstatus RENAME TO studysessionstatus_with_stale")
    op.execute("CREATE TYPE studysessionstatus AS ENUM ('ACTIVE', 'COMPLETED')")
    op.execute(
        "ALTER TABLE study_sessions_v2 ALTER COLUMN status "
        "TYPE studysessionstatus USING status::text::studysessionstatus"
    )
    op.execute("DROP TYPE studysessionstatus_with_stale")
    op.create_check_constraint(
        "ck_study_session_lifecycle",
        "study_sessions_v2",
        "(status = 'ACTIVE' AND completed_at IS NULL) OR "
        "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
    )
    op.create_index(
        "uq_study_active_session_per_user",
        "study_sessions_v2",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_study_active_session_room_user",
        "study_sessions_v2",
        ["room_id", "user_id"],
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "ix_study_completed_planned_block_duration",
        "study_sessions_v2",
        ["user_id", "plan_block_id"],
        postgresql_where=sa.text(
            "status = 'COMPLETED' AND plan_block_id IS NOT NULL"
        ),
    )
    op.drop_column("study_sessions_v2", "staled_at")
    op.drop_column("study_sessions_v2", "planned_duration_minutes")
    op.drop_column("study_sessions_v2", "mode")
    op.execute("DROP TYPE studysessionmode")
