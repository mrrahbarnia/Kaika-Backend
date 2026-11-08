"""make_prescription_report_id_non_nullable

Revision ID: f4a5b6c7d8e9
Revises: e3f4a5b6c7d8
Create Date: 2026-11-07 18:37:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f4a5b6c7d8e9"
down_revision: str | Sequence[str] | None = "e3f4a5b6c7d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "insight_student_prescriptions_report_id_fkey",
        "insight_student_prescriptions",
        type_="foreignkey",
    )
    op.alter_column(
        "insight_student_prescriptions",
        "report_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    op.create_foreign_key(
        "insight_student_prescriptions_report_id_fkey",
        "insight_student_prescriptions",
        "insight_reports",
        ["report_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column(
        "insight_student_patterns",
        sa.Column(
            "consecutive_clean_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "insight_student_patterns",
        sa.Column(
            "resolved_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("insight_student_patterns", "resolved_at")
    op.drop_column("insight_student_patterns", "consecutive_clean_count")
    op.drop_constraint(
        "insight_student_prescriptions_report_id_fkey",
        "insight_student_prescriptions",
        type_="foreignkey",
    )
    op.alter_column(
        "insight_student_prescriptions",
        "report_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )
    op.create_foreign_key(
        "insight_student_prescriptions_report_id_fkey",
        "insight_student_prescriptions",
        "insight_reports",
        ["report_id"],
        ["id"],
        ondelete="SET NULL",
    )
