"""add course context

Revision ID: e5c7a2b4d810
Revises: d4b6e8f90123
Create Date: 2026-08-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e5c7a2b4d810"
down_revision: str | Sequence[str] | None = "d4b6e8f90123"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    course_status = sa.Enum("DRAFT", "PUBLISHED", "ARCHIVED", name="coursestatus")
    batch_status = sa.Enum("DRAFT", "PUBLISHED", name="questionbatchstatus")
    pdf_import_status = sa.Enum(
        "REQUESTED", "PROCESSING", "FAILED", "REVIEW", name="pdfimportstatus"
    )
    pdf_source_status = sa.Enum(
        "STORED", "DELETION_PENDING", "DELETED", name="pdfsourcestatus"
    )
    attempt_status = sa.Enum("OPEN", "SUBMITTED", name="testattemptstatus")

    op.create_table(
        "course_courses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", course_status, nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND published_at IS NULL AND archived_at IS NULL) OR "
            "(status = 'PUBLISHED' AND published_at IS NOT NULL AND archived_at IS NULL) OR "
            "(status = 'ARCHIVED' AND published_at IS NOT NULL AND archived_at IS NOT NULL)",
            name="ck_course_lifecycle",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_course_courses_status", "course_courses", ["status"])
    op.create_index("ix_course_courses_created_by", "course_courses", ["created_by"])
    op.create_index(
        "ix_course_discovery",
        "course_courses",
        [sa.text("published_at DESC"), sa.text("id DESC")],
        postgresql_where=sa.text("status = 'PUBLISHED'"),
    )

    op.create_table(
        "course_units",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("early_access", sa.Boolean(), nullable=False),
        sa.CheckConstraint("position > 0", name="ck_course_unit_position_positive"),
        sa.ForeignKeyConstraint(
            ["course_id"], ["course_courses.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("course_id", "position", name="uq_course_unit_position"),
    )

    op.create_table(
        "course_missions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("unit_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("type_key", sa.String(64), nullable=False),
        sa.Column("early_access", sa.Boolean(), nullable=False),
        sa.Column("configuration_version", sa.Integer(), nullable=False),
        sa.Column("configuration", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint("position > 0", name="ck_course_mission_position_positive"),
        sa.CheckConstraint(
            "configuration_version > 0",
            name="ck_course_mission_configuration_version_positive",
        ),
        sa.ForeignKeyConstraint(["unit_id"], ["course_units.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("unit_id", "position", name="uq_course_mission_position"),
    )
    op.create_index("ix_course_missions_type_key", "course_missions", ["type_key"])

    op.create_table(
        "course_question_sources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("edition", sa.String(255), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "course_pdf_imports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("object_key", sa.String(1024), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("parser_version", sa.String(128), nullable=False),
        sa.Column("status", pdf_import_status, nullable=False),
        sa.Column("source_status", pdf_source_status, nullable=False),
        sa.Column("request_version", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error_code", sa.String(64), nullable=True),
        sa.Column("retryable", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("size_bytes > 0", name="ck_course_pdf_size_positive"),
        sa.CheckConstraint(
            "request_version > 0", name="ck_course_pdf_request_positive"
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_course_pdf_attempt_nonnegative"
        ),
        sa.CheckConstraint(
            "(status = 'FAILED' AND last_error_code IS NOT NULL) OR "
            "(status <> 'FAILED' AND last_error_code IS NULL)",
            name="ck_course_pdf_error_state",
        ),
        sa.CheckConstraint(
            "(source_status = 'DELETED' AND deleted_at IS NOT NULL) OR "
            "(source_status <> 'DELETED' AND deleted_at IS NULL)",
            name="ck_course_pdf_source_state",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["course_question_sources.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("object_key"),
    )
    op.create_index("ix_course_pdf_imports_status", "course_pdf_imports", ["status"])
    op.create_table(
        "course_question_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("import_id", sa.Uuid(), nullable=True),
        sa.Column("status", batch_status, nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'DRAFT' AND published_at IS NULL) OR "
            "(status = 'PUBLISHED' AND published_at IS NOT NULL)",
            name="ck_course_question_batch_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["course_question_sources.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["import_id"], ["course_pdf_imports.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("import_id"),
    )
    op.create_index(
        "ix_course_question_batches_source_id", "course_question_batches", ["source_id"]
    )
    op.create_index(
        "ix_course_question_batches_status", "course_question_batches", ["status"]
    )
    op.create_table(
        "course_questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("difficulty", sa.String(64), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "page_number IS NULL OR page_number > 0",
            name="ck_course_question_page_positive",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["course_question_batches.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_course_questions_batch_id", "course_questions", ["batch_id"])
    op.create_index(
        "ix_course_questions_difficulty", "course_questions", ["difficulty"]
    )
    op.create_table(
        "course_question_options",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "position BETWEEN 1 AND 4", name="ck_course_option_position"
        ),
        sa.ForeignKeyConstraint(
            ["question_id"], ["course_questions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "question_id", "position", name="uq_course_option_position"
        ),
    )
    op.create_index(
        "uq_course_question_correct_option",
        "course_question_options",
        ["question_id"],
        unique=True,
        postgresql_where=sa.text("is_correct"),
    )
    op.create_table(
        "course_mission_questions",
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("position > 0", name="ck_course_mission_question_position"),
        sa.ForeignKeyConstraint(
            ["mission_id"], ["course_missions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["question_id"], ["course_questions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("mission_id", "question_id"),
        sa.UniqueConstraint(
            "mission_id", "position", name="uq_course_mission_question_position"
        ),
    )

    op.create_table(
        "course_learner_progress",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "completed_at IS NULL OR enrolled_at IS NOT NULL",
            name="ck_course_completion_requires_enrollment",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"], ["course_courses.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("course_id", "user_id"),
    )
    op.create_index(
        "ix_course_learner_progress_user",
        "course_learner_progress",
        ["user_id", "course_id"],
    )
    op.create_table(
        "course_mission_completions",
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["mission_id"], ["course_missions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("mission_id", "user_id"),
    )
    op.create_index(
        "ix_course_mission_completions_user",
        "course_mission_completions",
        ["user_id", "mission_id"],
    )
    op.create_table(
        "course_unit_completions",
        sa.Column("unit_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["unit_id"], ["course_units.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("unit_id", "user_id"),
    )
    op.create_index(
        "ix_course_unit_completions_user",
        "course_unit_completions",
        ["user_id", "unit_id"],
    )
    op.create_table(
        "course_test_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("mission_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", attempt_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("correct_count", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "(status = 'OPEN' AND submitted_at IS NULL AND correct_count IS NULL) OR "
            "(status = 'SUBMITTED' AND submitted_at IS NOT NULL AND correct_count IS NOT NULL)",
            name="ck_course_test_attempt_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["mission_id"], ["course_missions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_course_test_attempts_mission_id", "course_test_attempts", ["mission_id"]
    )
    op.create_index(
        "ix_course_test_attempts_user_id", "course_test_attempts", ["user_id"]
    )
    op.create_index(
        "uq_course_open_attempt",
        "course_test_attempts",
        ["user_id", "mission_id"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_table(
        "course_test_attempt_questions",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("position > 0", name="ck_course_attempt_question_position"),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["course_test_attempts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["question_id"], ["course_questions.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("attempt_id", "question_id"),
        sa.UniqueConstraint(
            "attempt_id", "position", name="uq_course_attempt_question_position"
        ),
    )
    op.create_table(
        "course_test_attempt_answers",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("option_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["course_test_attempts.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["question_id"], ["course_questions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["option_id"], ["course_question_options.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("attempt_id", "question_id"),
    )


def downgrade() -> None:
    op.drop_table("course_test_attempt_answers")
    op.drop_table("course_test_attempt_questions")
    op.drop_index("uq_course_open_attempt", table_name="course_test_attempts")
    op.drop_index("ix_course_test_attempts_user_id", table_name="course_test_attempts")
    op.drop_index(
        "ix_course_test_attempts_mission_id", table_name="course_test_attempts"
    )
    op.drop_table("course_test_attempts")
    op.drop_index(
        "ix_course_unit_completions_user", table_name="course_unit_completions"
    )
    op.drop_table("course_unit_completions")
    op.drop_index(
        "ix_course_mission_completions_user", table_name="course_mission_completions"
    )
    op.drop_table("course_mission_completions")
    op.drop_index(
        "ix_course_learner_progress_user", table_name="course_learner_progress"
    )
    op.drop_table("course_learner_progress")
    op.drop_table("course_mission_questions")
    op.drop_index(
        "uq_course_question_correct_option", table_name="course_question_options"
    )
    op.drop_table("course_question_options")
    op.drop_index("ix_course_questions_difficulty", table_name="course_questions")
    op.drop_index("ix_course_questions_batch_id", table_name="course_questions")
    op.drop_table("course_questions")
    op.drop_index(
        "ix_course_question_batches_status", table_name="course_question_batches"
    )
    op.drop_index(
        "ix_course_question_batches_source_id", table_name="course_question_batches"
    )
    op.drop_table("course_question_batches")
    op.drop_index("ix_course_pdf_imports_status", table_name="course_pdf_imports")
    op.drop_table("course_pdf_imports")
    op.drop_table("course_question_sources")
    op.drop_index("ix_course_missions_type_key", table_name="course_missions")
    op.drop_table("course_missions")
    op.drop_table("course_units")
    op.drop_index("ix_course_discovery", table_name="course_courses")
    op.drop_index("ix_course_courses_created_by", table_name="course_courses")
    op.drop_index("ix_course_courses_status", table_name="course_courses")
    op.drop_table("course_courses")
    sa.Enum(name="testattemptstatus").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="pdfsourcestatus").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="pdfimportstatus").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="questionbatchstatus").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="coursestatus").drop(op.get_bind(), checkfirst=False)
