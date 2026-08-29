"""add learning directory

Revision ID: e5f3a9c2d781
Revises: c4e8a17b2d60
Create Date: 2026-08-28 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e5f3a9c2d781"
down_revision: str | Sequence[str] | None = "c4e8a17b2d60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("learning_catalog_items")
    op.drop_table("learning_catalog_state")

    op.create_table(
        "learning_directory_state",
        sa.Column("singleton_id", sa.Integer(), nullable=False),
        sa.Column("catalog_version", sa.BigInteger(), nullable=False),
        sa.Column("instructor_version", sa.BigInteger(), nullable=False),
        sa.Column("resource_version", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("singleton_id = 1", name="ck_learning_directory_singleton"),
        sa.CheckConstraint(
            "catalog_version >= 0", name="ck_learning_directory_catalog_version"
        ),
        sa.CheckConstraint(
            "instructor_version >= 0",
            name="ck_learning_directory_instructor_version",
        ),
        sa.CheckConstraint(
            "resource_version >= 0", name="ck_learning_directory_resource_version"
        ),
        sa.PrimaryKeyConstraint("singleton_id"),
    )
    op.execute(
        sa.text(
            "INSERT INTO learning_directory_state "
            "(singleton_id, catalog_version, instructor_version, resource_version, "
            "updated_at) VALUES (1, 0, 0, 0, now())"
        )
    )
    op.create_table(
        "learning_directory_catalog_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_catalog_item_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["learning_directory_catalog_items.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_learning_directory_catalog_items_parent_id"),
        "learning_directory_catalog_items",
        ["parent_id"],
        unique=False,
    )
    op.create_table(
        "learning_directory_instructors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_instructor_lifecycle",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "learning_directory_instructor_catalog_items",
        sa.Column("instructor_id", sa.Uuid(), nullable=False),
        sa.Column("catalog_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["catalog_id"],
            ["learning_directory_catalog_items.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["instructor_id"],
            ["learning_directory_instructors.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("instructor_id", "catalog_id"),
    )
    op.create_table(
        "learning_directory_resources",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_resource_lifecycle",
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("learning_directory_resources")
    op.drop_table("learning_directory_instructor_catalog_items")
    op.drop_table("learning_directory_instructors")
    op.drop_index(
        op.f("ix_learning_directory_catalog_items_parent_id"),
        table_name="learning_directory_catalog_items",
    )
    op.drop_table("learning_directory_catalog_items")
    op.drop_table("learning_directory_state")

    op.create_table(
        "learning_catalog_state",
        sa.Column("singleton_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("singleton_id = 1", name="ck_learning_catalog_singleton"),
        sa.CheckConstraint("version >= 0", name="ck_learning_catalog_version"),
        sa.PrimaryKeyConstraint("singleton_id"),
    )
    op.execute(
        sa.text(
            "INSERT INTO learning_catalog_state "
            "(singleton_id, version, updated_at) VALUES (1, 0, now())"
        )
    )
    op.create_table(
        "learning_catalog_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_catalog_item_lifecycle",
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["learning_catalog_items.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_learning_catalog_items_parent_id"),
        "learning_catalog_items",
        ["parent_id"],
        unique=False,
    )
