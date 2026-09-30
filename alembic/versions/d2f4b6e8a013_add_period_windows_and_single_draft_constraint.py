"""add period windows table and single draft constraint

Revision ID: d2f4b6e8a013
Revises: c1e3a5f7b902
Create Date: 2026-09-30 14:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d2f4b6e8a013"
down_revision: str | Sequence[str] | None = "c1e3a5f7b902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exam_analysis_period_windows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("max_exams", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "start_date <= end_date",
            name="ck_exam_period_windows_dates",
        ),
        sa.CheckConstraint(
            "max_exams > 0",
            name="ck_exam_period_windows_max_positive",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_exam_period_windows_dates",
        "exam_analysis_period_windows",
        ["start_date", "end_date"],
        unique=False,
    )
    op.execute(
        "ALTER TABLE exam_analysis_period_windows "
        "ADD CONSTRAINT exclude_overlapping_period_windows "
        "EXCLUDE USING gist (daterange(start_date, end_date, '[]') WITH &&)"
    )
    op.create_index(
        "uq_exam_analyses_student_draft",
        "exam_analyses",
        ["student_id"],
        unique=True,
        postgresql_where=sa.text("status = 'DRAFT'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_exam_analyses_student_draft",
        table_name="exam_analyses",
        postgresql_where=sa.text("status = 'DRAFT'"),
    )
    op.execute(
        "ALTER TABLE exam_analysis_period_windows "
        "DROP CONSTRAINT IF EXISTS exclude_overlapping_period_windows"
    )
    op.drop_index(
        "ix_exam_period_windows_dates",
        table_name="exam_analysis_period_windows",
    )
    op.drop_table("exam_analysis_period_windows")
