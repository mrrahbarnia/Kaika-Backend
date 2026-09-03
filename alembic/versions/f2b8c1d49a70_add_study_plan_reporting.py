"""add study plan daily reporting

Revision ID: f2b8c1d49a70
Revises: a6d4e9f8123b
Create Date: 2026-08-31 00:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f2b8c1d49a70"
down_revision: str | Sequence[str] | None = "a6d4e9f8123b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(*labels: str, name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*labels, name=name, create_type=False)


def _reset_plans() -> None:
    op.execute(sa.text("UPDATE study_sessions_v2 SET plan_block_id = NULL"))
    op.execute(sa.text("DELETE FROM study_plans"))


def upgrade() -> None:
    _reset_plans()
    op.create_index(
        "ix_study_completed_planned_block_duration",
        "study_sessions_v2",
        ["user_id", "plan_block_id"],
        postgresql_where=sa.text("status = 'COMPLETED' AND plan_block_id IS NOT NULL"),
    )
    op.alter_column(
        "study_plan_question_blocks",
        "question_count",
        new_column_name="suggested_question_count",
    )
    op.execute(
        sa.text(
            "CREATE TYPE questionoutcomereason AS ENUM "
            "('CARELESSNESS', 'CONCEPTUAL_WEAKNESS', 'FORGETFULNESS', "
            "'CALCULATION_PROBLEM', 'TIME_SHORTAGE', 'OPTION_HESITATION', 'OTHER')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE learningincompletereason AS ENUM "
            "('TIME_SHORTAGE', 'TOPIC_DIFFICULTY', 'DISTRACTION', 'FATIGUE', "
            "'INAPPROPRIATE_PLANNING', 'PERSONAL_PROBLEM', 'OTHER')"
        )
    )
    op.create_table(
        "study_plan_question_report_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("questions_block_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["questions_block_id"],
            ["study_plan_question_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
        sa.UniqueConstraint("questions_block_id"),
    )
    op.create_table(
        "study_plan_todo_reports",
        sa.Column("todo_id", sa.Uuid(), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_todo_reports_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["todo_id"], ["study_plan_todos.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("todo_id"),
    )
    op.create_table(
        "study_plan_activity_block_reports",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_activity_reports_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_activity_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_learning_block_reports",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "incomplete_reason",
            _enum(
                "TIME_SHORTAGE",
                "TOPIC_DIFFICULTY",
                "DISTRACTION",
                "FATIGUE",
                "INAPPROPRIATE_PLANNING",
                "PERSONAL_PROBLEM",
                "OTHER",
                name="learningincompletereason",
            ),
            nullable=True,
        ),
        sa.Column("incomplete_reason_other_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_learning_reports_note_not_blank",
        ),
        sa.CheckConstraint(
            "incomplete_reason_other_note IS NULL OR "
            "(incomplete_reason = 'OTHER' AND btrim(incomplete_reason_other_note) <> '')",
            name="ck_study_plan_learning_reports_other_note",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_learning_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_question_results",
        sa.Column("report_block_id", sa.Uuid(), nullable=False),
        sa.Column("actual_question_count", sa.BigInteger(), nullable=False),
        sa.Column("wrong_question_count", sa.BigInteger(), nullable=False),
        sa.Column("unanswered_question_count", sa.BigInteger(), nullable=False),
        sa.Column(
            "wrong_reason",
            _enum(
                "CARELESSNESS",
                "CONCEPTUAL_WEAKNESS",
                "FORGETFULNESS",
                "CALCULATION_PROBLEM",
                "TIME_SHORTAGE",
                "OPTION_HESITATION",
                "OTHER",
                name="questionoutcomereason",
            ),
            nullable=True,
        ),
        sa.Column(
            "unanswered_reason",
            _enum(
                "CARELESSNESS",
                "CONCEPTUAL_WEAKNESS",
                "FORGETFULNESS",
                "CALCULATION_PROBLEM",
                "TIME_SHORTAGE",
                "OPTION_HESITATION",
                "OTHER",
                name="questionoutcomereason",
            ),
            nullable=True,
        ),
        sa.Column("wrong_reason_other_note", sa.Text(), nullable=True),
        sa.Column("unanswered_reason_other_note", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "actual_question_count >= 0 AND wrong_question_count >= 0 AND "
            "unanswered_question_count >= 0 AND wrong_question_count + "
            "unanswered_question_count <= actual_question_count",
            name="ck_study_plan_question_results_counts",
        ),
        sa.CheckConstraint(
            "(wrong_question_count = 0 AND wrong_reason IS NULL) OR "
            "(wrong_question_count > 0 AND wrong_reason IS NOT NULL)",
            name="ck_study_plan_question_results_wrong_reason",
        ),
        sa.CheckConstraint(
            "(unanswered_question_count = 0 AND unanswered_reason IS NULL) OR "
            "(unanswered_question_count > 0 AND unanswered_reason IS NOT NULL)",
            name="ck_study_plan_question_results_unanswered_reason",
        ),
        sa.CheckConstraint(
            "wrong_reason_other_note IS NULL OR (wrong_reason = 'OTHER' AND "
            "btrim(wrong_reason_other_note) <> '')",
            name="ck_study_plan_question_results_wrong_other_note",
        ),
        sa.CheckConstraint(
            "unanswered_reason_other_note IS NULL OR (unanswered_reason = 'OTHER' AND "
            "btrim(unanswered_reason_other_note) <> '')",
            name="ck_study_plan_question_results_unanswered_other_note",
        ),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_question_results_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["report_block_id"],
            ["study_plan_question_report_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("report_block_id"),
    )


def downgrade() -> None:
    _reset_plans()
    op.drop_index(
        "ix_study_completed_planned_block_duration",
        table_name="study_sessions_v2",
    )
    op.drop_table("study_plan_question_results")
    op.drop_table("study_plan_learning_block_reports")
    op.drop_table("study_plan_activity_block_reports")
    op.drop_table("study_plan_todo_reports")
    op.drop_table("study_plan_question_report_blocks")
    op.execute(sa.text("DROP TYPE learningincompletereason"))
    op.execute(sa.text("DROP TYPE questionoutcomereason"))
    op.alter_column(
        "study_plan_question_blocks",
        "suggested_question_count",
        new_column_name="question_count",
    )
