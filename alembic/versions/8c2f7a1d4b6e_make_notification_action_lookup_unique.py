"""enforce unique notification action correlations

Revision ID: 8c2f7a1d4b6e
Revises: 7f4a1c2d9e30
Create Date: 2026-09-23 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "8c2f7a1d4b6e"
down_revision: str | Sequence[str] | None = "7f4a1c2d9e30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index(
            "uq_notification_action_lookup",
            "notification_messages",
            ["action_entity_id", "kind"],
            unique=True,
            postgresql_where=sa.text("action_entity_id IS NOT NULL"),
            postgresql_concurrently=True,
        )
        op.drop_index(
            "ix_notification_action_lookup",
            table_name="notification_messages",
            postgresql_where=sa.text("action_entity_id IS NOT NULL"),
            postgresql_concurrently=True,
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.create_index(
            "ix_notification_action_lookup",
            "notification_messages",
            ["action_entity_id", "kind"],
            unique=False,
            postgresql_where=sa.text("action_entity_id IS NOT NULL"),
            postgresql_concurrently=True,
        )
        op.drop_index(
            "uq_notification_action_lookup",
            table_name="notification_messages",
            postgresql_where=sa.text("action_entity_id IS NOT NULL"),
            postgresql_concurrently=True,
        )
