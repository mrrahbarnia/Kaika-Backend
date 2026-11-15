"""add_study_session_source_constraint_and_drop_academic_tables

Revision ID: a1b2c3d4e5f6
Revises: f4a5b6c7d8e9
Create Date: 2026-11-14 08:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "f4a5b6c7d8e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_study_session_source",
        "study_sessions_v2",
        "(catalog_id IS NOT NULL AND plan_block_id IS NULL) OR "
        "(catalog_id IS NULL AND plan_block_id IS NOT NULL)",
    )
    op.drop_constraint(
        "learning_directory_curriculum_catalog_items_curriculum_id_fkey",
        "learning_directory_curriculum_catalog_items",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_learning_directory_curricula_track_id"),
        table_name="learning_directory_curricula",
    )
    op.drop_index(
        op.f("ix_learning_directory_curricula_grade_id"),
        table_name="learning_directory_curricula",
    )
    op.drop_table("learning_directory_curricula")
    op.drop_index(
        op.f("ix_learning_directory_grades_stage_id"),
        table_name="learning_directory_grades",
    )
    op.drop_table("learning_directory_grades")
    op.drop_table("learning_directory_academic_tracks")
    op.drop_table("learning_directory_education_stages")


def downgrade() -> None:
    op.create_table(
        "learning_directory_education_stages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "code",
            postgresql.ENUM(
                "ELEMENTARY",
                "LOWER_SECONDARY",
                "UPPER_SECONDARY",
                name="educationstagecode",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR (NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_education_stage_lifecycle",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_learning_directory_education_stage_code"),
        sa.UniqueConstraint(
            "position", name="uq_learning_directory_education_stage_position"
        ),
    )
    op.create_table(
        "learning_directory_academic_tracks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "code",
            postgresql.ENUM(
                "MATHEMATICS",
                "EXPERIMENTAL_SCIENCES",
                "HUMANITIES",
                name="academictrackcode",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR (NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_academic_track_lifecycle",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_learning_directory_academic_track_code"),
        sa.UniqueConstraint(
            "position", name="uq_learning_directory_academic_track_position"
        ),
    )
    op.create_table(
        "learning_directory_grades",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("stage_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR (NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_grade_lifecycle",
        ),
        sa.CheckConstraint(
            "ordinal BETWEEN 10 AND 12",
            name="ck_learning_directory_grade_ordinal",
        ),
        sa.ForeignKeyConstraint(
            ["stage_id"],
            ["learning_directory_education_stages.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_learning_directory_grade_code"),
        sa.UniqueConstraint("ordinal", name="uq_learning_directory_grade_ordinal"),
        sa.UniqueConstraint("position", name="uq_learning_directory_grade_position"),
    )
    op.create_index(
        op.f("ix_learning_directory_grades_stage_id"),
        "learning_directory_grades",
        ["stage_id"],
        unique=False,
    )
    op.create_table(
        "learning_directory_curricula",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("grade_id", sa.Uuid(), nullable=False),
        sa.Column("track_id", sa.Uuid(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR (NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_curriculum_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["grade_id"],
            ["learning_directory_grades.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["track_id"],
            ["learning_directory_academic_tracks.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "grade_id",
            "track_id",
            name="uq_learning_directory_curriculum_combination",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        op.f("ix_learning_directory_curricula_grade_id"),
        "learning_directory_curricula",
        ["grade_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_learning_directory_curricula_track_id"),
        "learning_directory_curricula",
        ["track_id"],
        unique=False,
    )
    op.create_foreign_key(
        "learning_directory_curriculum_catalog_items_curriculum_id_fkey",
        "learning_directory_curriculum_catalog_items",
        "learning_directory_curricula",
        ["curriculum_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        "ck_study_session_source",
        "study_sessions_v2",
        type_="check",
    )
