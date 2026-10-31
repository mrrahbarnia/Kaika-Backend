"""add_insight_tables

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-10-26 23:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8c9d0e1f2a3"
down_revision: str | Sequence[str] | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create native enum types
    op.execute(
        "CREATE TYPE insightreportstatus AS ENUM ("
        "'GENERATING', 'SYNTHESIZING', 'PENDING_COUNSELOR_REVIEW', "
        "'PUBLISHED', 'EXPIRED_AUTO_PUBLISHED', 'REJECTED')"
    )
    op.execute(
        "CREATE TYPE patterntype AS ENUM ("
        "'SPEED_DEFICIT', 'EBBINGHAUS_DECAY', 'WINNING_FORMULA')"
    )
    op.execute(
        "CREATE TYPE patternstatus AS ENUM ("
        "'EMERGING', 'CONFIRMED', 'RESOLVED', 'DISMISSED')"
    )
    op.execute(
        "CREATE TYPE prescriptiontype AS ENUM ("
        "'ADD_TIMED_TESTS', 'INCREASE_REVIEW_DOSAGE')"
    )
    op.execute(
        "CREATE TYPE compliancestatus AS ENUM ("
        "'PENDING', 'COMPLIED', 'PARTIALLY_COMPLIED', 'IGNORED')"
    )
    op.execute(
        "CREATE TYPE outcomestatus AS ENUM ("
        "'PENDING', 'IMPROVED', 'UNRESOLVED')"
    )

    insight_report_status = postgresql.ENUM(
        "GENERATING",
        "SYNTHESIZING",
        "PENDING_COUNSELOR_REVIEW",
        "PUBLISHED",
        "EXPIRED_AUTO_PUBLISHED",
        "REJECTED",
        name="insightreportstatus",
        create_type=False,
    )
    pattern_type = postgresql.ENUM(
        "SPEED_DEFICIT",
        "EBBINGHAUS_DECAY",
        "WINNING_FORMULA",
        name="patterntype",
        create_type=False,
    )
    pattern_status = postgresql.ENUM(
        "EMERGING",
        "CONFIRMED",
        "RESOLVED",
        "DISMISSED",
        name="patternstatus",
        create_type=False,
    )
    prescription_type = postgresql.ENUM(
        "ADD_TIMED_TESTS",
        "INCREASE_REVIEW_DOSAGE",
        name="prescriptiontype",
        create_type=False,
    )
    compliance_status = postgresql.ENUM(
        "PENDING",
        "COMPLIED",
        "PARTIALLY_COMPLIED",
        "IGNORED",
        name="compliancestatus",
        create_type=False,
    )
    outcome_status = postgresql.ENUM(
        "PENDING",
        "IMPROVED",
        "UNRESOLVED",
        name="outcomestatus",
        create_type=False,
    )

    # 2. insight_reports
    op.create_table(
        "insight_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("period_start_date", sa.Date(), nullable=False),
        sa.Column("period_end_date", sa.Date(), nullable=False),
        sa.Column("status", insight_report_status, nullable=False),
        sa.Column("report_content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "has_habit_telemetry",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "counselor_reviewed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("counselor_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id",
            "period_start_date",
            "period_end_date",
            name="uq_insight_reports_period",
        ),
        sa.CheckConstraint(
            "period_start_date <= period_end_date",
            name="ck_insight_reports_period_dates",
        ),
    )
    op.create_index(
        "ix_insight_reports_student_period_page",
        "insight_reports",
        ["student_id", sa.literal_column("period_start_date DESC"), sa.literal_column("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_insight_reports_counselor_pending",
        "insight_reports",
        ["student_id", "status"],
        unique=False,
        postgresql_where=sa.text("status = 'PENDING_COUNSELOR_REVIEW'"),
    )
    op.create_index(
        "ix_insight_reports_synthesis_queue",
        "insight_reports",
        ["created_at", "id"],
        unique=False,
        postgresql_where=sa.text("status IN ('GENERATING', 'SYNTHESIZING')"),
    )

    # 3. insight_completed_exams
    op.create_table(
        "insight_completed_exams",
        sa.Column("exam_analysis_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("exam_title", sa.String(length=128), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("exam_analysis_id"),
    )
    op.create_index(
        "ix_insight_completed_exams_student_date",
        "insight_completed_exams",
        ["student_id", sa.literal_column("exam_date DESC"), sa.literal_column("exam_analysis_id DESC")],
        unique=False,
    )

    # 4. insight_report_exams
    op.create_table(
        "insight_report_exams",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("exam_analysis_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["report_id"], ["insight_reports.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["exam_analysis_id"],
            ["insight_completed_exams.exam_analysis_id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("report_id", "exam_analysis_id", name="pk_insight_report_exams"),
    )
    op.create_index(
        "ix_insight_report_exams_exam_id",
        "insight_report_exams",
        ["exam_analysis_id"],
        unique=False,
    )

    # 5. insight_student_patterns
    op.create_table(
        "insight_student_patterns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("pattern_type", pattern_type, nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.Column("status", pattern_status, nullable=False),
        sa.Column(
            "occurrences_count",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_detected_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id",
            "pattern_type",
            "catalog_id",
            name="uq_insight_student_patterns_key",
        ),
        sa.CheckConstraint(
            "occurrences_count >= 1",
            name="ck_insight_patterns_occurrences_positive",
        ),
    )
    op.create_index(
        "ix_insight_student_patterns_student_status",
        "insight_student_patterns",
        ["student_id", "status"],
        unique=False,
    )

    # 5. insight_student_prescriptions
    op.create_table(
        "insight_student_prescriptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("pattern_id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=True),
        sa.Column("prescription_type", prescription_type, nullable=False),
        sa.Column("target_block_count", sa.Integer(), nullable=False),
        sa.Column(
            "current_completed_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "compliance_status",
            compliance_status,
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column(
            "outcome_status",
            outcome_status,
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column(
            "prescribed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["pattern_id"], ["insight_student_patterns.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["report_id"], ["insight_reports.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "target_block_count > 0",
            name="ck_insight_prescriptions_target_positive",
        ),
        sa.CheckConstraint(
            "current_completed_count >= 0",
            name="ck_insight_prescriptions_completed_nonnegative",
        ),
    )
    op.create_index(
        "ix_insight_prescriptions_student_compliance",
        "insight_student_prescriptions",
        ["student_id", "compliance_status"],
        unique=False,
    )

    # 6. insight_daily_telemetry
    op.create_table(
        "insight_daily_telemetry",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=True),
        sa.Column(
            "planned_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "actual_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "unplanned_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "study_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "review_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "video_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "timed_question_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "practice_question_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "educational_question_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "exam_question_minutes",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "question_blocks_executed_count",
            sa.Integer(),
            server_default=sa.text("0"),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "student_id",
            "date",
            "catalog_id",
            postgresql_nulls_not_distinct=True,
            name="uq_insight_daily_telemetry_bucket",
        ),
    )
    op.create_index(
        "ix_insight_daily_telemetry_student_date",
        "insight_daily_telemetry",
        ["student_id", sa.literal_column("date DESC")],
        unique=False,
    )

    # 7. insight_block_question_results
    op.create_table(
        "insight_block_question_results",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.Column("question_mode", sa.String(length=32), nullable=False),
        sa.Column(
            "attempted_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "correct_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "wrong_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "unanswered_count",
            sa.Integer(),
            server_default=sa.text("0"),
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
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_index(
        "ix_insight_block_questions_student_date",
        "insight_block_question_results",
        ["student_id", "date"],
        unique=False,
    )

    # 8. insight_event_receipts
    op.create_table(
        "insight_event_receipts",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("handler_name", sa.String(length=128), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "event_id", "handler_name", name="pk_insight_event_receipts"
        ),
    )


def downgrade() -> None:
    op.drop_table("insight_event_receipts")

    op.drop_index(
        "ix_insight_block_questions_student_date",
        table_name="insight_block_question_results",
    )
    op.drop_table("insight_block_question_results")

    op.drop_index(
        "ix_insight_daily_telemetry_student_date",
        table_name="insight_daily_telemetry",
    )
    op.drop_table("insight_daily_telemetry")

    op.drop_index(
        "ix_insight_prescriptions_student_compliance",
        table_name="insight_student_prescriptions",
    )
    op.drop_table("insight_student_prescriptions")

    op.drop_index(
        "ix_insight_student_patterns_student_status",
        table_name="insight_student_patterns",
    )
    op.drop_table("insight_student_patterns")

    op.drop_index(
        "ix_insight_report_exams_exam_id",
        table_name="insight_report_exams",
    )
    op.drop_table("insight_report_exams")

    op.drop_index(
        "ix_insight_completed_exams_student_date",
        table_name="insight_completed_exams",
    )
    op.drop_table("insight_completed_exams")

    op.drop_index(
        "ix_insight_reports_counselor_pending",
        table_name="insight_reports",
        postgresql_where=sa.text("status = 'PENDING_COUNSELOR_REVIEW'"),
    )
    op.drop_index(
        "ix_insight_reports_synthesis_queue",
        table_name="insight_reports",
        postgresql_where=sa.text("status IN ('GENERATING', 'SYNTHESIZING')"),
    )
    op.drop_index(
        "ix_insight_reports_student_period_page",
        table_name="insight_reports",
    )
    op.drop_table("insight_reports")

    op.execute("DROP TYPE IF EXISTS outcomestatus")
    op.execute("DROP TYPE IF EXISTS compliancestatus")
    op.execute("DROP TYPE IF EXISTS prescriptiontype")
    op.execute("DROP TYPE IF EXISTS patternstatus")
    op.execute("DROP TYPE IF EXISTS patterntype")
    op.execute("DROP TYPE IF EXISTS insightreportstatus")
