"""add academic curricula

Revision ID: e3a5c7f9b124
Revises: d2f4b6e8a013
Create Date: 2026-09-30 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e3a5c7f9b124"
down_revision: str | Sequence[str] | None = "d2f4b6e8a013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

education_stage_code_enum = postgresql.ENUM(
    "ELEMENTARY",
    "LOWER_SECONDARY",
    "UPPER_SECONDARY",
    name="educationstagecode",
    create_type=False,
)
academic_track_code_enum = postgresql.ENUM(
    "MATHEMATICS",
    "EXPERIMENTAL_SCIENCES",
    "HUMANITIES",
    name="academictrackcode",
    create_type=False,
)


def upgrade() -> None:
    bind = op.get_bind()
    has_legacy_values = bool(
        bind.scalar(
            sa.text(
                "SELECT EXISTS (SELECT 1 FROM identity_profiles "
                "WHERE education_level IS NOT NULL OR grade_level IS NOT NULL)"
            )
        )
    )
    if has_legacy_values:
        raise RuntimeError(
            "academic curriculum migration requires legacy education fields to be empty"
        )

    education_stage_code_enum.create(bind, checkfirst=True)
    academic_track_code_enum.create(bind, checkfirst=True)
    op.add_column(
        "learning_directory_state",
        sa.Column(
            "academic_version",
            sa.BigInteger(),
            nullable=False,
            server_default="0",
        ),
    )
    op.alter_column(
        "learning_directory_state", "academic_version", server_default=None
    )
    op.create_check_constraint(
        "ck_learning_directory_academic_version",
        "learning_directory_state",
        "academic_version >= 0",
    )

    lifecycle = (
        "(is_active AND deleted_at IS NULL) OR "
        "(NOT is_active AND deleted_at IS NOT NULL)"
    )
    op.create_table(
        "learning_directory_education_stages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", education_stage_code_enum, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            lifecycle, name="ck_learning_directory_education_stage_lifecycle"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "code", name="uq_learning_directory_education_stage_code"
        ),
        sa.UniqueConstraint(
            "position", name="uq_learning_directory_education_stage_position"
        ),
    )
    op.create_table(
        "learning_directory_academic_tracks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", academic_track_code_enum, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            lifecycle, name="ck_learning_directory_academic_track_lifecycle"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "code", name="uq_learning_directory_academic_track_code"
        ),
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
            lifecycle, name="ck_learning_directory_grade_lifecycle"
        ),
        sa.CheckConstraint(
            "ordinal BETWEEN 1 AND 12", name="ck_learning_directory_grade_ordinal"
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
        "ix_learning_directory_grades_stage_id",
        "learning_directory_grades",
        ["stage_id"],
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
            lifecycle, name="ck_learning_directory_curriculum_lifecycle"
        ),
        sa.ForeignKeyConstraint(
            ["grade_id"], ["learning_directory_grades.id"], ondelete="RESTRICT"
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
        "ix_learning_directory_curricula_grade_id",
        "learning_directory_curricula",
        ["grade_id"],
    )
    op.create_index(
        "ix_learning_directory_curricula_track_id",
        "learning_directory_curricula",
        ["track_id"],
    )
    op.create_table(
        "learning_directory_curriculum_catalog_items",
        sa.Column("curriculum_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["curriculum_id"],
            ["learning_directory_curricula.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["learning_directory_catalog_items.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("curriculum_id", "catalog_id"),
    )
    op.create_index(
        "ix_learning_directory_curriculum_catalog_items_catalog_id",
        "learning_directory_curriculum_catalog_items",
        ["catalog_id"],
    )

    op.add_column(
        "identity_profiles", sa.Column("curriculum_id", sa.Uuid(), nullable=True)
    )
    op.drop_column("identity_profiles", "grade_level")
    op.drop_column("identity_profiles", "education_level")


def downgrade() -> None:
    op.add_column(
        "identity_profiles",
        sa.Column("education_level", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "identity_profiles",
        sa.Column("grade_level", sa.String(length=100), nullable=True),
    )
    op.drop_column("identity_profiles", "curriculum_id")

    op.drop_index(
        "ix_learning_directory_curriculum_catalog_items_catalog_id",
        table_name="learning_directory_curriculum_catalog_items",
    )
    op.drop_table("learning_directory_curriculum_catalog_items")
    op.drop_index(
        "ix_learning_directory_curricula_track_id",
        table_name="learning_directory_curricula",
    )
    op.drop_index(
        "ix_learning_directory_curricula_grade_id",
        table_name="learning_directory_curricula",
    )
    op.drop_table("learning_directory_curricula")
    op.drop_index(
        "ix_learning_directory_grades_stage_id",
        table_name="learning_directory_grades",
    )
    op.drop_table("learning_directory_grades")
    op.drop_table("learning_directory_academic_tracks")
    op.drop_table("learning_directory_education_stages")
    op.drop_constraint(
        "ck_learning_directory_academic_version",
        "learning_directory_state",
        type_="check",
    )
    op.drop_column("learning_directory_state", "academic_version")
    academic_track_code_enum.drop(op.get_bind(), checkfirst=True)
    education_stage_code_enum.drop(op.get_bind(), checkfirst=True)
