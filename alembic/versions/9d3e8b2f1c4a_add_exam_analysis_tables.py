"""add exam analysis tables and report projection

Revision ID: 9d3e8b2f1c4a
Revises: 8c2f7a1d4b6e
Create Date: 2026-09-26 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "9d3e8b2f1c4a"
down_revision: str | Sequence[str] | None = "8c2f7a1d4b6e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

exam_analysis_status_enum = sa.Enum(
    "DRAFT",
    "COMPLETED",
    name="examanalysisstatus",
)

response_status_enum = sa.Enum(
    "WRONG",
    "UNANSWERED",
    "CORRECT_UNCERTAIN",
    name="responsestatus",
)

question_reason_enum = sa.Enum(
    "NOT_STUDIED",
    "INCOMPLETE_LEARNING",
    "FORGOTTEN",
    "INSUFFICIENT_TEST_MASTERY",
    "TIME_SHORTAGE",
    "POOR_TIME_MANAGEMENT",
    "QUESTION_READING_OR_COMPREHENSION_ERROR",
    "SOLVING_OR_CALCULATION_ERROR",
    "HESITATION_BETWEEN_OPTIONS",
    "STRESS_OR_ANXIETY",
    "DISTRACTION_OR_LOW_FOCUS",
    "POOR_PHYSICAL_CONDITION",
    name="questionreason",
)

solution_understanding_enum = sa.Enum(
    "SELF_UNDERSTOOD",
    "UNDERSTOOD_WITH_SOLUTION",
    "STILL_NOT_UNDERSTOOD",
    name="solutionunderstanding",
)


def upgrade() -> None:
    op.create_table(
        "exam_analyses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("status", exam_analysis_status_enum, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(trim(title)) > 0",
            name="ck_exam_analyses_title_not_empty",
        ),
        sa.CheckConstraint(
            "version > 0",
            name="ck_exam_analyses_version_positive",
        ),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND completed_at IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
            name="ck_exam_analyses_lifecycle",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_exam_analyses_student_id",
        "exam_analyses",
        ["student_id"],
        unique=False,
    )
    op.create_index(
        "ix_exam_analyses_student_status",
        "exam_analyses",
        ["student_id", "status"],
        unique=False,
    )

    op.create_table(
        "exam_subject_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("exam_analysis_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("total_questions", sa.Integer(), nullable=False),
        sa.Column("correct", sa.Integer(), nullable=False),
        sa.Column("wrong", sa.Integer(), nullable=False),
        sa.Column("unanswered", sa.Integer(), nullable=False),
        sa.Column("uncertain_correct", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "total_questions > 0",
            name="ck_exam_subject_results_total_positive",
        ),
        sa.CheckConstraint(
            "correct >= 0 AND wrong >= 0 AND unanswered >= 0 AND uncertain_correct >= 0",
            name="ck_exam_subject_results_counts_non_negative",
        ),
        sa.CheckConstraint(
            "correct + wrong + unanswered = total_questions",
            name="ck_exam_subject_results_sum",
        ),
        sa.CheckConstraint(
            "uncertain_correct <= correct",
            name="ck_exam_subject_results_uncertain_le_correct",
        ),
        sa.ForeignKeyConstraint(
            ["exam_analysis_id"],
            ["exam_analyses.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exam_analysis_id",
            "subject_id",
            name="uq_exam_subject_results_analysis_subject",
        ),
    )
    op.create_index(
        "ix_exam_subject_results_exam_analysis_id",
        "exam_subject_results",
        ["exam_analysis_id"],
        unique=False,
    )
    op.create_index(
        "ix_exam_subject_results_subject_id",
        "exam_subject_results",
        ["subject_id"],
        unique=False,
    )

    op.create_table(
        "exam_question_analyses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("exam_subject_result_id", sa.Uuid(), nullable=False),
        sa.Column("question_number", sa.Integer(), nullable=False),
        sa.Column("topic_id", sa.Uuid(), nullable=False),
        sa.Column("response_status", response_status_enum, nullable=False),
        sa.Column("reason", question_reason_enum, nullable=False),
        sa.Column(
            "solution_understanding",
            solution_understanding_enum,
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "question_number > 0",
            name="ck_exam_question_analyses_qnum_positive",
        ),
        sa.ForeignKeyConstraint(
            ["exam_subject_result_id"],
            ["exam_subject_results.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "exam_subject_result_id",
            "question_number",
            name="uq_exam_question_analyses_subject_qnum",
        ),
    )
    op.create_index(
        "ix_exam_question_analyses_exam_subject_result_id",
        "exam_question_analyses",
        ["exam_subject_result_id"],
        unique=False,
    )
    op.create_index(
        "ix_exam_question_analyses_topic_id",
        "exam_question_analyses",
        ["topic_id"],
        unique=False,
    )

    op.create_table(
        "exam_analysis_reports",
        sa.Column("exam_analysis_id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column(
            "report_data",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["exam_analysis_id"],
            ["exam_analyses.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("exam_analysis_id"),
    )
    op.create_index(
        "ix_exam_analysis_reports_student_id",
        "exam_analysis_reports",
        ["student_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_exam_analysis_reports_student_id",
        table_name="exam_analysis_reports",
    )
    op.drop_table("exam_analysis_reports")

    op.drop_index(
        "ix_exam_question_analyses_topic_id",
        table_name="exam_question_analyses",
    )
    op.drop_index(
        "ix_exam_question_analyses_exam_subject_result_id",
        table_name="exam_question_analyses",
    )
    op.drop_table("exam_question_analyses")

    op.drop_index(
        "ix_exam_subject_results_subject_id",
        table_name="exam_subject_results",
    )
    op.drop_index(
        "ix_exam_subject_results_exam_analysis_id",
        table_name="exam_subject_results",
    )
    op.drop_table("exam_subject_results")

    op.drop_index(
        "ix_exam_analyses_student_status",
        table_name="exam_analyses",
    )
    op.drop_index(
        "ix_exam_analyses_student_id",
        table_name="exam_analyses",
    )
    op.drop_table("exam_analyses")

    solution_understanding_enum.drop(op.get_bind(), checkfirst=True)
    question_reason_enum.drop(op.get_bind(), checkfirst=True)
    response_status_enum.drop(op.get_bind(), checkfirst=True)
    exam_analysis_status_enum.drop(op.get_bind(), checkfirst=True)
