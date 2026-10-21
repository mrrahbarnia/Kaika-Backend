"""counselor_gamification

Revision ID: c3d4e5f6a7b8
Revises: b4f8c1d3e2a5
Create Date: 2026-10-20 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: str | Sequence[str] | None = "b4f8c1d3e2a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create gamificationrole enum
    op.execute("CREATE TYPE gamificationrole AS ENUM ('STUDENT', 'COUNSELOR')")

    # 2. Add STUDENTS to achievementcode enum
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE achievementcode ADD VALUE IF NOT EXISTS 'STUDENTS'")

    gamification_role = postgresql.ENUM(
        "STUDENT",
        "COUNSELOR",
        name="gamificationrole",
        create_type=False,
    )

    # 3. Add columns to gamification_profiles
    op.add_column(
        "gamification_profiles",
        sa.Column(
            "role",
            gamification_role,
            server_default=sa.text("'STUDENT'"),
            nullable=False,
        ),
    )
    op.add_column(
        "gamification_profiles",
        sa.Column(
            "assigned_student_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_gamification_assigned_students_nonnegative",
        "gamification_profiles",
        "assigned_student_count >= 0",
    )

    # 4. Update gamification_achievements and gamification_achievement_definitions
    op.drop_constraint(
        "fk_gamification_achievement_definition",
        "gamification_achievements",
        type_="foreignkey",
    )
    op.drop_constraint(
        "gamification_achievement_definitions_pkey",
        "gamification_achievement_definitions",
        type_="primary",
    )

    op.add_column(
        "gamification_achievement_definitions",
        sa.Column(
            "role",
            gamification_role,
            server_default=sa.text("'STUDENT'"),
            nullable=False,
        ),
    )
    op.create_primary_key(
        "gamification_achievement_definitions_pkey",
        "gamification_achievement_definitions",
        ["role", "achievement_code", "level"],
    )

    op.add_column(
        "gamification_achievements",
        sa.Column(
            "role",
            gamification_role,
            server_default=sa.text("'STUDENT'"),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_gamification_achievement_definition",
        "gamification_achievements",
        "gamification_achievement_definitions",
        ["role", "achievement_code", "achievement_level"],
        ["role", "achievement_code", "level"],
    )

    # 5. Create gamification_counselor_students table
    op.create_table(
        "gamification_counselor_students",
        sa.Column("counselor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("student_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_event_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["counselor_id"],
            ["gamification_profiles.user_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("counselor_id", "student_id"),
        sa.UniqueConstraint("source_event_id"),
    )

    # 6. Seed initial counselor achievement definitions
    op.execute(
        """
        INSERT INTO gamification_achievement_definitions (role, achievement_code, level, required_progress, reward_xp, reward_frozen_days, enabled)
        VALUES
            ('COUNSELOR', 'REFERRALS', 1, 1, 50, 0, true),
            ('COUNSELOR', 'REFERRALS', 2, 5, 150, 0, true),
            ('COUNSELOR', 'REFERRALS', 3, 10, 300, 0, true),
            ('COUNSELOR', 'STUDENTS', 1, 1, 50, 0, true),
            ('COUNSELOR', 'STUDENTS', 2, 5, 150, 0, true),
            ('COUNSELOR', 'STUDENTS', 3, 10, 300, 0, true)
        ON CONFLICT (role, achievement_code, level) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_table("gamification_counselor_students")

    op.drop_constraint(
        "fk_gamification_achievement_definition",
        "gamification_achievements",
        type_="foreignkey",
    )
    op.drop_column("gamification_achievements", "role")

    op.execute("DELETE FROM gamification_achievement_definitions WHERE role = 'COUNSELOR'")

    op.drop_constraint(
        "gamification_achievement_definitions_pkey",
        "gamification_achievement_definitions",
        type_="primary",
    )
    op.drop_column("gamification_achievement_definitions", "role")
    op.create_primary_key(
        "gamification_achievement_definitions_pkey",
        "gamification_achievement_definitions",
        ["achievement_code", "level"],
    )
    op.create_foreign_key(
        "fk_gamification_achievement_definition",
        "gamification_achievements",
        "gamification_achievement_definitions",
        ["achievement_code", "achievement_level"],
        ["achievement_code", "level"],
    )

    op.drop_constraint(
        "ck_gamification_assigned_students_nonnegative",
        "gamification_profiles",
        type_="check",
    )
    op.drop_column("gamification_profiles", "assigned_student_count")
    op.drop_column("gamification_profiles", "role")

    op.execute("DROP TYPE gamificationrole")

