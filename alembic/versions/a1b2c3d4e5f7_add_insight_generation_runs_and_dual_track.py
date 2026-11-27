"""add_insight_generation_runs_and_dual_track_schema

Revision ID: a1b2c3d4e5f7
Revises: f8a9b0c1d2e3
Create Date: 2026-11-24 19:50:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f7"
down_revision: str | Sequence[str] | None = "f8a9b0c1d2e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create insight_generation_runs table (Slice 6)
    op.create_table(
        "insight_generation_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("period_start_date", sa.Date(), nullable=False),
        sa.Column("period_end_date", sa.Date(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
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
        sa.Column("last_processed_student_id", sa.Uuid(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "RUNNING",
                "COMPLETED",
                "FAILED",
                name="generationrunstatus",
            ),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column(
            "reports_created_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "nudges_emitted_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "period_start_date <= period_end_date",
            name="ck_insight_generation_runs_period_dates",
        ),
        sa.CheckConstraint(
            "(period_end_date - period_start_date) >= 2",
            name="ck_insight_generation_runs_min_duration",
        ),
        sa.CheckConstraint(
            "reports_created_count >= 0 AND nudges_emitted_count >= 0",
            name="ck_insight_generation_runs_counts_nonnegative",
        ),
        postgresql.ExcludeConstraint(
            (
                sa.func.daterange(
                    sa.column("period_start_date"),
                    sa.column("period_end_date"),
                    "[]",
                ),
                "&&",
            ),
            where=sa.text("status <> 'FAILED'"),
            name="ex_insight_generation_runs_no_overlap",
            using="gist",
        ),
    )

    op.add_column(
        "insight_reports",
        sa.Column("generation_run_id", sa.Uuid(), nullable=False),
    )
    op.create_foreign_key(
        "fk_insight_reports_generation_run_id",
        "insight_reports",
        "insight_generation_runs",
        ["generation_run_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_insight_reports_generation_run_id",
        "insight_reports",
        ["generation_run_id"],
        unique=False,
    )

    # 2. Create standalone PostgreSQL enums needed by altered tables (Slice 4)
    insight_exam_provider_enum = postgresql.ENUM(
        "MAZE",
        "GHALAMCHI",
        name="insightexamprovider",
    )
    insight_exam_provider_enum.create(op.get_bind(), checkfirst=True)

    catalog_scope_enum = postgresql.ENUM(
        "SUBJECT",
        "SECTION",
        name="catalogscope",
    )
    catalog_scope_enum.create(op.get_bind(), checkfirst=True)

    activation_status_enum = postgresql.ENUM(
        "ACTIVE",
        "DORMANT_BACKLOG",
        "AWAITING_RETEST",
        name="prescriptionactivationstatus",
    )
    activation_status_enum.create(op.get_bind(), checkfirst=True)

    # 3. Extend insight_completed_exams with strict schedule metadata
    op.add_column(
        "insight_completed_exams",
        sa.Column("scheduled_exam_id", sa.Uuid(), nullable=False),
    )
    op.add_column(
        "insight_completed_exams",
        sa.Column(
            "provider",
            sa.Enum("MAZE", "GHALAMCHI", name="insightexamprovider"),
            nullable=False,
        ),
    )
    op.add_column(
        "insight_completed_exams",
        sa.Column("curriculum_id", sa.Uuid(), nullable=False),
    )
    op.add_column(
        "insight_completed_exams",
        sa.Column("exam_season_id", sa.Uuid(), nullable=False),
    )
    op.create_index(
        "ix_insight_completed_exams_student_season_date",
        "insight_completed_exams",
        ["student_id", "exam_season_id", sa.text("exam_date DESC")],
        unique=False,
    )

    # 4. Extend insight_student_patterns with catalog_scope and subject_id
    op.add_column(
        "insight_student_patterns",
        sa.Column("subject_id", sa.Uuid(), nullable=False),
    )
    op.add_column(
        "insight_student_patterns",
        sa.Column(
            "catalog_scope",
            sa.Enum("SUBJECT", "SECTION", name="catalogscope"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_insight_patterns_scope_subject_consistency",
        "insight_student_patterns",
        "(catalog_scope = 'SUBJECT' AND subject_id = catalog_id) "
        "OR (catalog_scope = 'SECTION' AND subject_id <> catalog_id)",
    )

    # 5. Extend insight_student_prescriptions with activation_status and baseline error metrics,
    #    and drop redundant student_id (owned via pattern_id -> insight_student_patterns & report_id)
    op.drop_column("insight_student_prescriptions", "student_id")
    op.add_column(
        "insight_student_prescriptions",
        sa.Column(
            "activation_status",
            sa.Enum(
                "ACTIVE",
                "DORMANT_BACKLOG",
                "AWAITING_RETEST",
                name="prescriptionactivationstatus",
            ),
            nullable=False,
        ),
    )
    op.add_column(
        "insight_student_prescriptions",
        sa.Column("baseline_error_count", sa.Integer(), nullable=False),
    )
    op.add_column(
        "insight_student_prescriptions",
        sa.Column("baseline_error_rate", sa.Float(), nullable=False),
    )
    op.create_check_constraint(
        "ck_insight_prescriptions_baseline_nonnegative",
        "insight_student_prescriptions",
        "baseline_error_count >= 0 AND baseline_error_rate >= 0.0 AND baseline_error_rate <= 1.0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_insight_prescriptions_baseline_nonnegative",
        "insight_student_prescriptions",
        type_="check",
    )
    op.drop_column("insight_student_prescriptions", "baseline_error_rate")
    op.drop_column("insight_student_prescriptions", "baseline_error_count")
    op.drop_column("insight_student_prescriptions", "activation_status")
    op.add_column(
        "insight_student_prescriptions",
        sa.Column("student_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            "UPDATE insight_student_prescriptions AS pr "
            "SET student_id = p.student_id "
            "FROM insight_student_patterns AS p "
            "WHERE pr.pattern_id = p.id"
        )
    )
    op.alter_column("insight_student_prescriptions", "student_id", nullable=False)

    op.drop_constraint(
        "ck_insight_patterns_scope_subject_consistency",
        "insight_student_patterns",
        type_="check",
    )
    op.drop_column("insight_student_patterns", "catalog_scope")
    op.drop_column("insight_student_patterns", "subject_id")

    op.drop_index(
        "ix_insight_completed_exams_student_season_date",
        table_name="insight_completed_exams",
    )
    op.drop_column("insight_completed_exams", "exam_season_id")
    op.drop_column("insight_completed_exams", "curriculum_id")
    op.drop_column("insight_completed_exams", "provider")
    op.drop_column("insight_completed_exams", "scheduled_exam_id")

    op.drop_index(
        "ix_insight_reports_generation_run_id",
        table_name="insight_reports",
    )
    op.drop_constraint(
        "fk_insight_reports_generation_run_id",
        "insight_reports",
        type_="foreignkey",
    )
    op.drop_column("insight_reports", "generation_run_id")

    op.drop_table("insight_generation_runs")

    postgresql.ENUM(name="prescriptionactivationstatus").drop(
        op.get_bind(), checkfirst=True
    )
    postgresql.ENUM(name="catalogscope").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="insightexamprovider").drop(op.get_bind(), checkfirst=True)
    postgresql.ENUM(name="generationrunstatus").drop(op.get_bind(), checkfirst=True)
