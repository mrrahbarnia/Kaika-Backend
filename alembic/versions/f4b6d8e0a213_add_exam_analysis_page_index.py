"""add exam analysis page index

Revision ID: f4b6d8e0a213
Revises: e3a5c7f9b124
Create Date: 2026-10-03 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f4b6d8e0a213"
down_revision: str | Sequence[str] | None = "e3a5c7f9b124"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_exam_analyses_student_exam_date_page",
            "exam_analyses",
            [
                "student_id",
                sa.literal_column("exam_date DESC"),
                sa.literal_column("id DESC"),
            ],
            unique=False,
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.drop_index(
            "ix_exam_analyses_student_exam_date_page",
            table_name="exam_analyses",
            postgresql_concurrently=True,
        )
