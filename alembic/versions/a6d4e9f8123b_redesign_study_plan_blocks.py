"""redesign study plan content

Revision ID: a6d4e9f8123b
Revises: e5f3a9c2d781
Create Date: 2026-08-29 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a6d4e9f8123b"
down_revision: str | Sequence[str] | None = "e5f3a9c2d781"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(*labels: str, name: str) -> postgresql.ENUM:
    return postgresql.ENUM(*labels, name=name, create_type=False)


def _create_redesigned_enums() -> None:
    op.execute(
        sa.text("CREATE TYPE todokind AS ENUM ('WAKE_UP', 'SLEEP', 'OTHER')")
    )
    op.execute(
        sa.text(
            "CREATE TYPE blockkind AS ENUM "
            "('ACTIVITY', 'STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS', 'QUESTION_REPORT')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE activitytype AS ENUM "
            "('SCHOOL', 'CLASS', 'BREAKFAST', 'LUNCH', 'DINNER', 'REST', 'OTHER')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE studymaterial AS ENUM "
            "('TEXTBOOK', 'SUPPLEMENTARY_BOOK_LESSON', 'CLASS_NOTES')"
        )
    )
    op.execute(sa.text("CREATE TYPE questiontype AS ENUM ('TEST', 'DESCRIPTIVE')"))
    op.execute(
        sa.text(
            "CREATE TYPE questionmode AS ENUM "
            "('EDUCATIONAL', 'PRACTICE', 'TIMED', 'EXAM')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE questionorigin AS ENUM "
            "('SUPPLEMENTARY_BOOK_LESSON', 'EXAM_QUESTIONS')"
        )
    )


def _create_previous_enums() -> None:
    op.execute(sa.text("CREATE TYPE blockkind AS ENUM ('ACTIVITY', 'STUDY')"))
    op.execute(
        sa.text(
            "CREATE TYPE activitytype AS ENUM "
            "('SCHOOL', 'CLASS', 'MEAL', 'REST', 'OTHER')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE studymethod AS ENUM "
            "('STUDY', 'REVIEW', 'VIDEO', 'QUESTIONS')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE studymaterial AS ENUM "
            "('TEXTBOOK', 'SUPPLEMENTARY_BOOK_LESSON', 'CLASS_NOTES')"
        )
    )
    op.execute(
        sa.text(
            "CREATE TYPE questiontype AS ENUM ('MULTIPLE_CHOICE', 'DESCRIPTIVE')"
        )
    )


def _drop_current_blocks() -> None:
    op.drop_table("study_plan_study_blocks")
    op.drop_table("study_plan_activity_blocks")
    op.drop_index("ix_study_plan_blocks_plan_time", table_name="study_plan_blocks")
    op.drop_table("study_plan_blocks")
    op.execute(sa.text("DROP TYPE questiontype"))
    op.execute(sa.text("DROP TYPE studymaterial"))
    op.execute(sa.text("DROP TYPE studymethod"))
    op.execute(sa.text("DROP TYPE activitytype"))
    op.execute(sa.text("DROP TYPE blockkind"))


def _create_redesigned_blocks() -> None:
    _create_redesigned_enums()
    op.create_table(
        "study_plan_todos",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            _enum("WAKE_UP", "SLEEP", "OTHER", name="todokind"),
            nullable=False,
        ),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "position >= 0", name="ck_study_plan_todos_position_nonnegative"
        ),
        sa.CheckConstraint(
            "(kind IN ('WAKE_UP', 'SLEEP') AND scheduled_at IS NOT NULL "
            "AND text IS NULL) OR "
            "(kind = 'OTHER' AND text IS NOT NULL AND btrim(text) <> '')",
            name="ck_study_plan_todos_content",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_plans.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "position", name="uq_study_plan_todos_plan_position"
        ),
    )
    op.create_index(
        "uq_study_plan_todos_fixed_kind",
        "study_plan_todos",
        ["plan_id", "kind"],
        unique=True,
        postgresql_where=sa.text("kind IN ('WAKE_UP', 'SLEEP')"),
    )
    op.create_table(
        "study_plan_blocks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "kind",
            _enum(
                "ACTIVITY",
                "STUDY",
                "REVIEW",
                "VIDEO",
                "QUESTIONS",
                "QUESTION_REPORT",
                name="blockkind",
            ),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "starts_at < ends_at", name="ck_study_plan_blocks_time_order"
        ),
        sa.CheckConstraint(
            "note IS NULL OR btrim(note) <> ''",
            name="ck_study_plan_blocks_note_not_blank",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_plans.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "starts_at", name="uq_study_plan_blocks_plan_start"
        ),
    )
    op.create_index(
        "ix_study_plan_blocks_plan_time",
        "study_plan_blocks",
        ["plan_id", "starts_at"],
    )
    op.create_table(
        "study_plan_activity_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column(
            "activity_type",
            _enum(
                "SCHOOL",
                "CLASS",
                "BREAKFAST",
                "LUNCH",
                "DINNER",
                "REST",
                "OTHER",
                name="activitytype",
            ),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_learning_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_material_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column(
            "material",
            _enum(
                "TEXTBOOK",
                "SUPPLEMENTARY_BOOK_LESSON",
                "CLASS_NOTES",
                name="studymaterial",
            ),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_learning_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_material_block_resources",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_material_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id", "resource_id"),
    )
    op.create_table(
        "study_plan_video_block_instructors",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("instructor_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_learning_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id", "instructor_id"),
    )
    op.create_table(
        "study_plan_question_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column(
            "question_type",
            _enum("TEST", "DESCRIPTIVE", name="questiontype"),
            nullable=False,
        ),
        sa.Column(
            "question_mode",
            _enum(
                "EDUCATIONAL", "PRACTICE", "TIMED", "EXAM", name="questionmode"
            ),
            nullable=False,
        ),
        sa.Column(
            "question_origin",
            _enum(
                "SUPPLEMENTARY_BOOK_LESSON",
                "EXAM_QUESTIONS",
                name="questionorigin",
            ),
            nullable=False,
        ),
        sa.Column("question_count", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "question_count IS NULL OR question_count > 0",
            name="ck_study_plan_question_blocks_count_positive",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_learning_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_question_block_resources",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["block_id"],
            ["study_plan_question_blocks.block_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("block_id", "resource_id"),
    )


def _drop_redesigned_blocks() -> None:
    op.drop_table("study_plan_question_block_resources")
    op.drop_table("study_plan_question_blocks")
    op.drop_table("study_plan_video_block_instructors")
    op.drop_table("study_plan_material_block_resources")
    op.drop_table("study_plan_material_blocks")
    op.drop_table("study_plan_learning_blocks")
    op.drop_table("study_plan_activity_blocks")
    op.drop_index("ix_study_plan_blocks_plan_time", table_name="study_plan_blocks")
    op.drop_table("study_plan_blocks")
    op.drop_index(
        "uq_study_plan_todos_fixed_kind", table_name="study_plan_todos"
    )
    op.drop_table("study_plan_todos")
    op.execute(sa.text("DROP TYPE questionorigin"))
    op.execute(sa.text("DROP TYPE questionmode"))
    op.execute(sa.text("DROP TYPE questiontype"))
    op.execute(sa.text("DROP TYPE studymaterial"))
    op.execute(sa.text("DROP TYPE activitytype"))
    op.execute(sa.text("DROP TYPE blockkind"))
    op.execute(sa.text("DROP TYPE todokind"))


def _create_previous_blocks() -> None:
    _create_previous_enums()
    op.create_table(
        "study_plan_blocks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("plan_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "kind", _enum("ACTIVITY", "STUDY", name="blockkind"), nullable=False
        ),
        sa.CheckConstraint(
            "starts_at < ends_at", name="ck_study_plan_blocks_time_order"
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["study_plans.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "plan_id", "starts_at", name="uq_study_plan_blocks_plan_start"
        ),
    )
    op.create_index(
        "ix_study_plan_blocks_plan_time",
        "study_plan_blocks",
        ["plan_id", "starts_at"],
    )
    op.create_table(
        "study_plan_activity_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column(
            "activity_type",
            _enum("SCHOOL", "CLASS", "MEAL", "REST", "OTHER", name="activitytype"),
            nullable=False,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "activity_type = 'OTHER' OR note IS NULL",
            name="ck_study_plan_activity_blocks_note",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )
    op.create_table(
        "study_plan_study_blocks",
        sa.Column("block_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.Column(
            "study_method",
            _enum("STUDY", "REVIEW", "VIDEO", "QUESTIONS", name="studymethod"),
            nullable=False,
        ),
        sa.Column(
            "study_material",
            _enum(
                "TEXTBOOK",
                "SUPPLEMENTARY_BOOK_LESSON",
                "CLASS_NOTES",
                name="studymaterial",
            ),
            nullable=True,
        ),
        sa.Column(
            "question_type",
            _enum("MULTIPLE_CHOICE", "DESCRIPTIVE", name="questiontype"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "(study_method IN ('STUDY', 'REVIEW') AND study_material IS NOT NULL "
            "AND question_type IS NULL) OR "
            "(study_method = 'QUESTIONS' AND study_material IS NULL "
            "AND question_type IS NOT NULL) OR "
            "(study_method = 'VIDEO' AND study_material IS NULL AND question_type IS NULL)",
            name="ck_study_plan_study_blocks_subtype",
        ),
        sa.ForeignKeyConstraint(
            ["block_id"], ["study_plan_blocks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("block_id"),
    )


def upgrade() -> None:
    op.execute(sa.text("UPDATE study_sessions_v2 SET plan_block_id = NULL"))
    op.execute(sa.text("DELETE FROM study_plans"))
    _drop_current_blocks()
    op.drop_constraint(
        "ck_study_plans_awake_window", "study_plans", type_="check"
    )
    op.drop_column("study_plans", "sleep_at")
    op.drop_column("study_plans", "wake_at")
    _create_redesigned_blocks()


def downgrade() -> None:
    op.execute(sa.text("UPDATE study_sessions_v2 SET plan_block_id = NULL"))
    op.execute(sa.text("DELETE FROM study_plans"))
    _drop_redesigned_blocks()
    op.add_column(
        "study_plans",
        sa.Column("wake_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.add_column(
        "study_plans",
        sa.Column("sleep_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_check_constraint(
        "ck_study_plans_awake_window", "study_plans", "wake_at < sleep_at"
    )
    _create_previous_blocks()
