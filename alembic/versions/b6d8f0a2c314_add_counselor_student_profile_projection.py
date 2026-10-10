"""add counselor student profile projection

Revision ID: b6d8f0a2c314
Revises: a5c7e9f1b324
Create Date: 2026-10-10 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b6d8f0a2c314"
down_revision: str | Sequence[str] | None = "a5c7e9f1b324"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "counselor_relation_student_profiles",
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("full_name", sa.String(length=511), nullable=False),
        sa.Column("normalized_full_name", sa.String(length=511), nullable=False),
        sa.Column("curriculum_id", sa.Uuid(), nullable=False),
        sa.Column(
            "identity_updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column("identity_event_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["student_id"],
            ["counselor_relation_students.student_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("student_id"),
    )
    op.create_index(
        "ix_counselor_relation_student_profiles_curriculum_id",
        "counselor_relation_student_profiles",
        ["curriculum_id"],
        unique=False,
    )
    op.create_index(
        "ix_counselor_relation_student_profiles_name_trgm",
        "counselor_relation_student_profiles",
        ["normalized_full_name"],
        unique=False,
        postgresql_using="gin",
        postgresql_ops={"normalized_full_name": "gin_trgm_ops"},
    )


def downgrade() -> None:
    op.drop_index(
        "ix_counselor_relation_student_profiles_name_trgm",
        table_name="counselor_relation_student_profiles",
        postgresql_using="gin",
        postgresql_ops={"normalized_full_name": "gin_trgm_ops"},
    )
    op.drop_index(
        "ix_counselor_relation_student_profiles_curriculum_id",
        table_name="counselor_relation_student_profiles",
    )
    op.drop_table("counselor_relation_student_profiles")
