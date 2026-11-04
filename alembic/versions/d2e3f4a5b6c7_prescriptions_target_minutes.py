"""prescriptions_target_minutes

Revision ID: d2e3f4a5b6c7
Revises: c1d2e3f4a5b6
Create Date: 2026-11-04 18:20:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d2e3f4a5b6c7"
down_revision: str | Sequence[str] | None = "c1d2e3f4a5b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE prescriptiontype ADD VALUE IF NOT EXISTS 'STRENGTHEN_FOUNDATIONAL_PRACTICE'"
    )
    op.execute("ALTER TYPE outcomestatus ADD VALUE IF NOT EXISTS 'PARTIALLY_IMPROVED'")
    op.execute(
        "ALTER TYPE outcomestatus ADD VALUE IF NOT EXISTS 'PARTIALLY_IMPROVED'"
    )

    op.drop_constraint(
        "ck_insight_prescriptions_target_positive",
        "insight_student_prescriptions",
        type_="check",
    )
    op.drop_constraint(
        "ck_insight_prescriptions_completed_nonnegative",
        "insight_student_prescriptions",
        type_="check",
    )

    op.alter_column(
        "insight_student_prescriptions",
        "target_block_count",
        new_column_name="target_minutes",
    )
    op.alter_column(
        "insight_student_prescriptions",
        "current_completed_count",
        new_column_name="current_completed_minutes",
    )

    op.create_check_constraint(
        "ck_insight_prescriptions_target_positive",
        "insight_student_prescriptions",
        "target_minutes > 0",
    )
    op.create_check_constraint(
        "ck_insight_prescriptions_completed_nonnegative",
        "insight_student_prescriptions",
        "current_completed_minutes >= 0",
    )

    op.execute(
        "CREATE TYPE telemetryquestionmode AS ENUM ("
        "'TIMED', 'PRACTICE', 'EDUCATIONAL', 'EXAM')"
    )
    op.execute(
        "ALTER TABLE insight_block_question_results "
        "ALTER COLUMN question_mode TYPE telemetryquestionmode "
        "USING UPPER(question_mode)::telemetryquestionmode"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE insight_block_question_results "
        "ALTER COLUMN question_mode TYPE VARCHAR(32)"
    )
    op.execute("DROP TYPE IF EXISTS telemetryquestionmode")

    op.drop_constraint(
        "ck_insight_prescriptions_target_positive",
        "insight_student_prescriptions",
        type_="check",
    )
    op.drop_constraint(
        "ck_insight_prescriptions_completed_nonnegative",
        "insight_student_prescriptions",
        type_="check",
    )

    op.alter_column(
        "insight_student_prescriptions",
        "target_minutes",
        new_column_name="target_block_count",
    )
    op.alter_column(
        "insight_student_prescriptions",
        "current_completed_minutes",
        new_column_name="current_completed_count",
    )

    op.create_check_constraint(
        "ck_insight_prescriptions_target_positive",
        "insight_student_prescriptions",
        "target_block_count > 0",
    )
    op.create_check_constraint(
        "ck_insight_prescriptions_completed_nonnegative",
        "insight_student_prescriptions",
        "current_completed_count >= 0",
    )
