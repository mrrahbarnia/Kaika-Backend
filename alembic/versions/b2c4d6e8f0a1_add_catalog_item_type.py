"""add catalog item type enum and column

Revision ID: b2c4d6e8f0a1
Revises: 9d3e8b2f1c4a
Create Date: 2026-09-27 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b2c4d6e8f0a1"
down_revision: str | Sequence[str] | None = "9d3e8b2f1c4a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

catalog_item_type_enum = sa.Enum(
    "SUBJECT",
    "COURSE",
    "CHAPTER",
    "SECTION",
    "DISCOURSE",
    "SUBTOPIC",
    name="catalogitemtype",
)


def upgrade() -> None:
    catalog_item_type_enum.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "learning_directory_catalog_items",
        sa.Column(
            "item_type",
            catalog_item_type_enum,
            nullable=False,
            server_default="SUBJECT",
        ),
    )
    op.alter_column(
        "learning_directory_catalog_items",
        "item_type",
        server_default=None,
    )
    op.create_index(
        "ix_learning_directory_catalog_items_item_type",
        "learning_directory_catalog_items",
        ["item_type"],
        unique=False,
    )
    op.create_index(
        "ix_learning_directory_catalog_items_type_active",
        "learning_directory_catalog_items",
        ["item_type", "is_active"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_learning_directory_catalog_items_type_active",
        table_name="learning_directory_catalog_items",
    )
    op.drop_index(
        "ix_learning_directory_catalog_items_item_type",
        table_name="learning_directory_catalog_items",
    )
    op.drop_column("learning_directory_catalog_items", "item_type")
    catalog_item_type_enum.drop(op.get_bind(), checkfirst=True)
