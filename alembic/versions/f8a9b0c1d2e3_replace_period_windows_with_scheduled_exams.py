"""replace_period_windows_with_scheduled_exams

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
Create Date: 2026-11-23 22:15:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f8a9b0c1d2e3"
down_revision: str | Sequence[str] | None = "e7f8a9b0c1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Remove legacy period windows table
    op.drop_index(
        "ix_exam_period_windows_dates", table_name="exam_analysis_period_windows"
    )
    op.drop_table("exam_analysis_period_windows")

    # 2. Create exam_seasons and scheduled_exams hierarchy
    op.create_table(
        "exam_seasons",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("ACADEMIC_YEAR", "SUMMER", name="examseasonkind"),
            nullable=False,
        ),
        sa.Column("jalali_year", sa.SmallInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "jalali_year >= 1400 AND jalali_year <= 1500",
            name="ck_exam_seasons_jalali_year_range",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "kind",
            "jalali_year",
            name="uq_exam_seasons_kind_jalali_year",
        ),
    )
    op.create_index(
        "uq_exam_seasons_single_active",
        "exam_seasons",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )

    op.create_table(
        "scheduled_exams",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "provider",
            sa.Enum("MAZE", "GHALAMCHI", name="examprovider"),
            nullable=False,
        ),
        sa.Column("curriculum_id", sa.Uuid(), nullable=False),
        sa.Column("exam_season_id", sa.Uuid(), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["exam_season_id"],
            ["exam_seasons.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider",
            "curriculum_id",
            "exam_date",
            name="uq_scheduled_exams_provider_curriculum_date",
        ),
    )
    op.create_index(
        op.f("ix_scheduled_exams_exam_season_id"),
        "scheduled_exams",
        ["exam_season_id"],
        unique=False,
    )

    op.create_table(
        "scheduled_exam_subjects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scheduled_exam_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("total_questions", sa.Integer(), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "total_questions > 0",
            name="ck_scheduled_exam_subjects_total_positive",
        ),
        sa.CheckConstraint(
            "display_order >= 0",
            name="ck_scheduled_exam_subjects_display_order_non_negative",
        ),
        sa.ForeignKeyConstraint(
            ["scheduled_exam_id"],
            ["scheduled_exams.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scheduled_exam_id",
            "subject_id",
            name="uq_scheduled_exam_subjects_exam_subject",
        ),
        sa.UniqueConstraint(
            "scheduled_exam_id",
            "display_order",
            name="uq_scheduled_exam_subjects_exam_order",
        ),
    )
    op.create_index(
        op.f("ix_scheduled_exam_subjects_scheduled_exam_id"),
        "scheduled_exam_subjects",
        ["scheduled_exam_id"],
        unique=False,
    )

    op.create_table(
        "scheduled_exam_subject_sections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scheduled_exam_subject_id", sa.Uuid(), nullable=False),
        sa.Column("section_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["scheduled_exam_subject_id"],
            ["scheduled_exam_subjects.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "scheduled_exam_subject_id",
            "section_id",
            name="uq_scheduled_exam_subject_sections_subject_section",
        ),
    )
    op.create_index(
        op.f("ix_scheduled_exam_subject_sections_scheduled_exam_subject_id"),
        "scheduled_exam_subject_sections",
        ["scheduled_exam_subject_id"],
        unique=False,
    )

    # 3. Clean-slate reset of pre-production exam_analyses rows before adding NOT NULL FKs
    op.execute(sa.text("TRUNCATE TABLE exam_analyses CASCADE"))

    # 4. Normalize exam_analyses
    op.drop_constraint(
        "ck_exam_analyses_title_not_empty", "exam_analyses", type_="check"
    )
    op.drop_index("ix_exam_analyses_student_exam_date_page", table_name="exam_analyses")
    op.drop_column("exam_analyses", "title")
    op.drop_column("exam_analyses", "exam_date")
    op.add_column(
        "exam_analyses",
        sa.Column("scheduled_exam_id", sa.Uuid(), nullable=False),
    )
    op.create_foreign_key(
        "fk_exam_analyses_scheduled_exam_id",
        "exam_analyses",
        "scheduled_exams",
        ["scheduled_exam_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_exam_analyses_scheduled_exam_id"),
        "exam_analyses",
        ["scheduled_exam_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_exam_analyses_student_scheduled_exam",
        "exam_analyses",
        ["student_id", "scheduled_exam_id"],
    )

    # 5. Normalize exam_subject_results (keep total_questions for DB sum CHECK)
    op.drop_constraint(
        "uq_exam_subject_results_analysis_subject",
        "exam_subject_results",
        type_="unique",
    )
    op.drop_index(
        op.f("ix_exam_subject_results_subject_id"), table_name="exam_subject_results"
    )
    op.drop_column("exam_subject_results", "subject_id")
    op.add_column(
        "exam_subject_results",
        sa.Column("scheduled_exam_subject_id", sa.Uuid(), nullable=False),
    )
    op.create_foreign_key(
        "fk_exam_subject_results_scheduled_exam_subject_id",
        "exam_subject_results",
        "scheduled_exam_subjects",
        ["scheduled_exam_subject_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_exam_subject_results_scheduled_exam_subject_id"),
        "exam_subject_results",
        ["scheduled_exam_subject_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_exam_subject_results_analysis_scheduled_subject",
        "exam_subject_results",
        ["exam_analysis_id", "scheduled_exam_subject_id"],
    )

    # 6. Normalize exam_question_analyses (FK to scheduled_exam_subject_sections)
    op.drop_index(
        op.f("ix_exam_question_analyses_topic_id"),
        table_name="exam_question_analyses",
    )
    op.drop_column("exam_question_analyses", "topic_id")
    op.add_column(
        "exam_question_analyses",
        sa.Column("scheduled_exam_subject_section_id", sa.Uuid(), nullable=False),
    )
    op.create_foreign_key(
        "fk_exam_question_analyses_scheduled_section_id",
        "exam_question_analyses",
        "scheduled_exam_subject_sections",
        ["scheduled_exam_subject_section_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_exam_question_analyses_scheduled_exam_subject_section_id"),
        "exam_question_analyses",
        ["scheduled_exam_subject_section_id"],
        unique=False,
    )

    # 7. Normalize exam_analysis_reports
    op.drop_index(
        "ix_exam_analysis_reports_student_id", table_name="exam_analysis_reports"
    )
    op.drop_column("exam_analysis_reports", "student_id")
    op.drop_column("exam_analysis_reports", "exam_date")


def downgrade() -> None:
    op.execute(sa.text("TRUNCATE TABLE exam_analyses CASCADE"))

    # Restore exam_analysis_reports
    op.add_column(
        "exam_analysis_reports",
        sa.Column("exam_date", sa.Date(), nullable=False),
    )
    op.add_column(
        "exam_analysis_reports",
        sa.Column("student_id", sa.Uuid(), nullable=False),
    )
    op.create_index(
        "ix_exam_analysis_reports_student_id",
        "exam_analysis_reports",
        ["student_id"],
        unique=False,
    )

    # Restore exam_question_analyses
    op.drop_index(
        op.f("ix_exam_question_analyses_scheduled_exam_subject_section_id"),
        table_name="exam_question_analyses",
    )
    op.drop_constraint(
        "fk_exam_question_analyses_scheduled_section_id",
        "exam_question_analyses",
        type_="foreignkey",
    )
    op.drop_column("exam_question_analyses", "scheduled_exam_subject_section_id")
    op.add_column(
        "exam_question_analyses",
        sa.Column("topic_id", sa.Uuid(), nullable=False),
    )
    op.create_index(
        op.f("ix_exam_question_analyses_topic_id"),
        "exam_question_analyses",
        ["topic_id"],
        unique=False,
    )

    # Restore exam_subject_results
    op.drop_constraint(
        "uq_exam_subject_results_analysis_scheduled_subject",
        "exam_subject_results",
        type_="unique",
    )
    op.drop_index(
        op.f("ix_exam_subject_results_scheduled_exam_subject_id"),
        table_name="exam_subject_results",
    )
    op.drop_constraint(
        "fk_exam_subject_results_scheduled_exam_subject_id",
        "exam_subject_results",
        type_="foreignkey",
    )
    op.drop_column("exam_subject_results", "scheduled_exam_subject_id")
    op.add_column(
        "exam_subject_results",
        sa.Column("subject_id", sa.Uuid(), nullable=False),
    )
    op.create_index(
        op.f("ix_exam_subject_results_subject_id"),
        "exam_subject_results",
        ["subject_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_exam_subject_results_analysis_subject",
        "exam_subject_results",
        ["exam_analysis_id", "subject_id"],
    )

    # Restore exam_analyses
    op.drop_constraint(
        "uq_exam_analyses_student_scheduled_exam", "exam_analyses", type_="unique"
    )
    op.drop_index(
        op.f("ix_exam_analyses_scheduled_exam_id"), table_name="exam_analyses"
    )
    op.drop_constraint(
        "fk_exam_analyses_scheduled_exam_id", "exam_analyses", type_="foreignkey"
    )
    op.drop_column("exam_analyses", "scheduled_exam_id")
    op.add_column(
        "exam_analyses",
        sa.Column("exam_date", sa.Date(), nullable=False),
    )
    op.add_column(
        "exam_analyses",
        sa.Column("title", sa.String(length=255), nullable=False),
    )
    op.create_check_constraint(
        "ck_exam_analyses_title_not_empty",
        "exam_analyses",
        "length(trim(title)) > 0",
    )
    op.create_index(
        "ix_exam_analyses_student_exam_date_page",
        "exam_analyses",
        [
            "student_id",
            sa.literal_column("exam_date DESC"),
            sa.literal_column("id DESC"),
        ],
        unique=False,
    )

    # Drop scheduled_exams hierarchy, exam_seasons, and enums
    op.drop_index(
        op.f("ix_scheduled_exam_subject_sections_scheduled_exam_subject_id"),
        table_name="scheduled_exam_subject_sections",
    )
    op.drop_table("scheduled_exam_subject_sections")
    op.drop_index(
        op.f("ix_scheduled_exam_subjects_scheduled_exam_id"),
        table_name="scheduled_exam_subjects",
    )
    op.drop_table("scheduled_exam_subjects")
    op.drop_index(
        op.f("ix_scheduled_exams_exam_season_id"),
        table_name="scheduled_exams",
    )
    op.drop_table("scheduled_exams")
    op.drop_index(
        "uq_exam_seasons_single_active",
        table_name="exam_seasons",
    )
    op.drop_table("exam_seasons")
    postgresql.ENUM("MAZE", "GHALAMCHI", name="examprovider").drop(
        op.get_bind(), checkfirst=True
    )
    postgresql.ENUM("ACADEMIC_YEAR", "SUMMER", name="examseasonkind").drop(
        op.get_bind(), checkfirst=True
    )

    # Restore exam_analysis_period_windows
    op.create_table(
        "exam_analysis_period_windows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("max_exams", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        postgresql.ExcludeConstraint(
            (sa.text("daterange(start_date, end_date, '[]')"), "&&"),
            using="gist",
            name="exclude_overlapping_period_windows",
        ),
        sa.CheckConstraint("max_exams > 0", name="ck_exam_period_windows_max_positive"),
        sa.CheckConstraint(
            "start_date <= end_date", name="ck_exam_period_windows_dates"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_exam_period_windows_dates",
        "exam_analysis_period_windows",
        ["start_date", "end_date"],
        unique=False,
    )
