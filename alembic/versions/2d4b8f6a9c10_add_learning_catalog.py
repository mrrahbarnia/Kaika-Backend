"""add learning catalog

Revision ID: 2d4b8f6a9c10
Revises: baa560fe8be9
Create Date: 2026-08-25 00:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "2d4b8f6a9c10"
down_revision: str | Sequence[str] | None = "baa560fe8be9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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
    op.add_column(
        "study_sessions_v2", sa.Column("catalog_id", sa.Uuid(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("study_sessions_v2", "catalog_id")
    op.drop_index(
        op.f("ix_learning_catalog_items_parent_id"),
        table_name="learning_catalog_items",
    )
    op.drop_table("learning_catalog_items")
    op.drop_table("learning_catalog_state")
