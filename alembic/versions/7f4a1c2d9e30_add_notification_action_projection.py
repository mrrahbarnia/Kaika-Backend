"""add notification action projection fields

Revision ID: 7f4a1c2d9e30
Revises: 601f6c155c29
Create Date: 2026-09-23 00:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7f4a1c2d9e30"
down_revision: str | Sequence[str] | None = "601f6c155c29"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "notification_messages",
        sa.Column("action_status", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "notification_messages",
        sa.Column("action_entity_id", sa.Uuid(), nullable=True),
    )
    op.create_check_constraint(
        "ck_notification_message_action_pair",
        "notification_messages",
        "(action_status IS NULL AND action_entity_id IS NULL) OR "
        "(action_status IS NOT NULL AND action_entity_id IS NOT NULL)",
    )
    op.create_index(
        "ix_notification_action_lookup",
        "notification_messages",
        ["action_entity_id", "kind"],
        unique=False,
        postgresql_where=sa.text("action_entity_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_notification_action_lookup",
        table_name="notification_messages",
        postgresql_where=sa.text("action_entity_id IS NOT NULL"),
    )
    op.drop_constraint(
        "ck_notification_message_action_pair",
        "notification_messages",
        type_="check",
    )
    op.drop_column("notification_messages", "action_entity_id")
    op.drop_column("notification_messages", "action_status")
