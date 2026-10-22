"""counselor_and_student_profile_extension_tables

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-10-21 16:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5f6a7b8c9d0"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create gamification_student_profiles
    op.create_table(
        "gamification_student_profiles",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("gamification_profiles.user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("streak_days", sa.Integer(), nullable=False),
        sa.Column("longest_streak_days", sa.Integer(), nullable=False),
        sa.Column("frozen_days", sa.Integer(), nullable=False),
        sa.Column("last_finalized_date", sa.Date(), nullable=False),
        sa.Column("last_reconciled_date", sa.Date(), nullable=False),
        sa.CheckConstraint(
            "streak_days >= 0", name="ck_gamification_student_streak_nonnegative"
        ),
        sa.CheckConstraint(
            "longest_streak_days >= 0",
            name="ck_gamification_student_longest_streak_nonnegative",
        ),
        sa.CheckConstraint(
            "longest_streak_days >= streak_days",
            name="ck_gamification_student_longest_streak_ge_current",
        ),
        sa.CheckConstraint(
            "frozen_days >= 0", name="ck_gamification_student_frozen_nonnegative"
        ),
        sa.CheckConstraint(
            "last_reconciled_date >= last_finalized_date",
            name="ck_gamification_student_reconciliation_order",
        ),
    )
    op.create_index(
        "ix_gamification_student_profiles_finalization",
        "gamification_student_profiles",
        ["last_finalized_date", "user_id"],
    )

    # 2. Create gamification_counselor_profiles
    op.create_table(
        "gamification_counselor_profiles",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("gamification_profiles.user_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "current_student_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "peak_student_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "current_student_count >= 0",
            name="ck_gamification_counselor_current_students_nonnegative",
        ),
        sa.CheckConstraint(
            "peak_student_count >= 0",
            name="ck_gamification_counselor_peak_students_nonnegative",
        ),
        sa.CheckConstraint(
            "peak_student_count >= current_student_count",
            name="ck_gamification_counselor_peak_ge_current",
        ),
    )

    # 3. Add columns to gamification_counselor_students
    op.add_column(
        "gamification_counselor_students",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )
    op.add_column(
        "gamification_counselor_students",
        sa.Column(
            "disconnected_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    # 4. Migrate data from gamification_profiles to extension tables
    op.execute(
        """
        INSERT INTO gamification_student_profiles (
            user_id, streak_days, longest_streak_days, frozen_days,
            last_finalized_date, last_reconciled_date
        )
        SELECT user_id, streak_days, longest_streak_days, frozen_days,
               last_finalized_date, last_reconciled_date
        FROM gamification_profiles
        WHERE role = 'STUDENT'
        """
    )
    op.execute(
        """
        INSERT INTO gamification_counselor_profiles (
            user_id, current_student_count, peak_student_count
        )
        SELECT user_id, assigned_student_count, assigned_student_count
        FROM gamification_profiles
        WHERE role = 'COUNSELOR'
        """
    )

    # 5. Drop deprecated constraints, index, and columns from gamification_profiles
    op.drop_index(
        "ix_gamification_profiles_finalization",
        table_name="gamification_profiles",
    )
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
    op.drop_constraint(
        "ck_gamification_streak_nonnegative",
        "gamification_profiles",
        type_="check",
    )
    op.drop_constraint(
        "ck_gamification_assigned_students_nonnegative",
        "gamification_profiles",
        type_="check",
    )
    op.drop_constraint(
        "ck_gamification_frozen_nonnegative",
        "gamification_profiles",
        type_="check",
    )
    op.drop_constraint(
        "ck_gamification_reconciliation_order",
        "gamification_profiles",
        type_="check",
    )

    op.drop_column("gamification_profiles", "streak_days")
    op.drop_column("gamification_profiles", "longest_streak_days")
    op.drop_column("gamification_profiles", "assigned_student_count")
    op.drop_column("gamification_profiles", "frozen_days")
    op.drop_column("gamification_profiles", "last_finalized_date")
    op.drop_column("gamification_profiles", "last_reconciled_date")


def downgrade() -> None:
    # Reverse changes
    op.add_column(
        "gamification_profiles",
        sa.Column("streak_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "gamification_profiles",
        sa.Column("longest_streak_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "gamification_profiles",
        sa.Column("assigned_student_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "gamification_profiles",
        sa.Column("frozen_days", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "gamification_profiles",
        sa.Column("last_finalized_date", sa.Date(), server_default=sa.text("CURRENT_DATE"), nullable=False),
    )
    op.add_column(
        "gamification_profiles",
        sa.Column("last_reconciled_date", sa.Date(), server_default=sa.text("CURRENT_DATE"), nullable=False),
    )

    op.execute(
        """
        UPDATE gamification_profiles p
        SET streak_days = s.streak_days,
            longest_streak_days = s.longest_streak_days,
            frozen_days = s.frozen_days,
            last_finalized_date = s.last_finalized_date,
            last_reconciled_date = s.last_reconciled_date
        FROM gamification_student_profiles s
        WHERE p.user_id = s.user_id
        """
    )
    op.execute(
        """
        UPDATE gamification_profiles p
        SET assigned_student_count = c.current_student_count
        FROM gamification_counselor_profiles c
        WHERE p.user_id = c.user_id
        """
    )

    op.create_index(
        "ix_gamification_profiles_finalization",
        "gamification_profiles",
        ["last_finalized_date", "user_id"],
    )
    op.create_check_constraint(
        "ck_gamification_streak_nonnegative",
        "gamification_profiles",
        "streak_days >= 0",
    )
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
    op.create_check_constraint(
        "ck_gamification_assigned_students_nonnegative",
        "gamification_profiles",
        "assigned_student_count >= 0",
    )
    op.create_check_constraint(
        "ck_gamification_frozen_nonnegative",
        "gamification_profiles",
        "frozen_days >= 0",
    )
    op.create_check_constraint(
        "ck_gamification_reconciliation_order",
        "gamification_profiles",
        "last_reconciled_date >= last_finalized_date",
    )

    op.drop_column("gamification_counselor_students", "disconnected_at")
    op.drop_column("gamification_counselor_students", "is_active")

    op.drop_table("gamification_counselor_profiles")
    op.drop_index(
        "ix_gamification_student_profiles_finalization",
        table_name="gamification_student_profiles",
    )
    op.drop_table("gamification_student_profiles")

