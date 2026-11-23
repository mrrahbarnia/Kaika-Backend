"""add_insight_plan_projections_and_schema_cleanup

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-11-22 16:35:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7f8a9b0c1d2"
down_revision: str | Sequence[str] | None = "d6e7f8a9b0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Single denormalized plan projection table with typed JSONB blocks
    op.create_table(
        "insight_study_plan_projections",
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("creator_id", sa.Uuid(), nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=False),
        sa.Column("plan_created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "blocks",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "revision",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "is_deleted",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("plan_id"),
        sa.CheckConstraint(
            "revision >= 0",
            name="ck_insight_study_plan_projections_revision_nonnegative",
        ),
    )
    op.create_index(
        "ix_insight_study_plan_projections_counselor_cleanup",
        "insight_study_plan_projections",
        ["student_id", "creator_id", "plan_date"],
        unique=False,
        postgresql_where=sa.text("is_deleted = false AND creator_id <> student_id"),
    )

    # 2. Drop redundant indexes
    op.drop_index(
        "ix_insight_prescriptions_student_compliance",
        table_name="insight_student_prescriptions",
    )
    op.drop_index(
        "ix_insight_daily_telemetry_student_date",
        table_name="insight_daily_telemetry",
    )
    op.drop_index(
        "ix_insight_student_patterns_student_status",
        table_name="insight_student_patterns",
    )

    # 3. Add FK indexes on insight_student_prescriptions
    op.create_index(
        "ix_insight_prescriptions_pattern_id",
        "insight_student_prescriptions",
        ["pattern_id"],
        unique=False,
    )
    op.create_index(
        "ix_insight_prescriptions_report_id",
        "insight_student_prescriptions",
        ["report_id"],
        unique=False,
    )

    # 4. Add missing non-negative check constraints
    op.create_check_constraint(
        "ck_insight_patterns_clean_nonnegative",
        "insight_student_patterns",
        "consecutive_clean_count >= 0",
    )
    op.create_check_constraint(
        "ck_insight_block_questions_counts_nonnegative",
        "insight_block_question_results",
        "attempted_count >= 0 "
        "AND correct_count >= 0 "
        "AND wrong_count >= 0 "
        "AND unanswered_count >= 0",
    )
    op.create_check_constraint(
        "ck_insight_daily_telemetry_nonnegative",
        "insight_daily_telemetry",
        "planned_minutes >= 0 "
        "AND actual_minutes >= 0 "
        "AND unplanned_minutes >= 0 "
        "AND study_minutes >= 0 "
        "AND review_minutes >= 0 "
        "AND video_minutes >= 0 "
        "AND timed_question_minutes >= 0 "
        "AND practice_question_minutes >= 0 "
        "AND educational_question_minutes >= 0 "
        "AND exam_question_minutes >= 0 "
        "AND review_question_minutes >= 0 "
        "AND question_blocks_executed_count >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_insight_daily_telemetry_nonnegative",
        "insight_daily_telemetry",
        type_="check",
    )
    op.drop_constraint(
        "ck_insight_block_questions_counts_nonnegative",
        "insight_block_question_results",
        type_="check",
    )
    op.drop_constraint(
        "ck_insight_patterns_clean_nonnegative",
        "insight_student_patterns",
        type_="check",
    )

    op.drop_index(
        "ix_insight_prescriptions_report_id",
        table_name="insight_student_prescriptions",
    )
    op.drop_index(
        "ix_insight_prescriptions_pattern_id",
        table_name="insight_student_prescriptions",
    )

    op.create_index(
        "ix_insight_student_patterns_student_status",
        "insight_student_patterns",
        ["student_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_insight_daily_telemetry_student_date",
        "insight_daily_telemetry",
        ["student_id", sa.literal_column("date DESC")],
        unique=False,
    )
    op.create_index(
        "ix_insight_prescriptions_student_compliance",
        "insight_student_prescriptions",
        ["student_id", "compliance_status"],
        unique=False,
    )

    op.drop_index(
        "ix_insight_study_plan_projections_counselor_cleanup",
        table_name="insight_study_plan_projections",
        postgresql_where=sa.text("is_deleted = false AND creator_id <> student_id"),
    )
    op.drop_table("insight_study_plan_projections")
