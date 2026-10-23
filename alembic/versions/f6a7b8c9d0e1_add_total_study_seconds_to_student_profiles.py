"""add_total_study_seconds_to_student_profiles

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-10-23 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: str | Sequence[str] | None = "e5f6a7b8c9d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "gamification_student_profiles",
        sa.Column(
            "total_study_seconds",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.execute(
        """
        UPDATE gamification_student_profiles gsp
        SET total_study_seconds = COALESCE(sub.total_seconds, 0)
        FROM (
            SELECT user_id, SUM(EXTRACT(EPOCH FROM (completed_at - started_at)))::bigint AS total_seconds
            FROM gamification_study_sessions
            GROUP BY user_id
        ) sub
        WHERE gsp.user_id = sub.user_id
        """
    )
    op.create_check_constraint(
        "ck_gamification_student_total_study_seconds_nonnegative",
        "gamification_student_profiles",
        "total_study_seconds >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_gamification_student_total_study_seconds_nonnegative",
        "gamification_student_profiles",
        type_="check",
    )
    op.drop_column("gamification_student_profiles", "total_study_seconds")

