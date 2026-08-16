"""add PostgreSQL events Outbox tables

Revision ID: 75d3c8b91e42
Revises: c27a16d34a01
Create Date: 2026-08-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "75d3c8b91e42"
down_revision: str | Sequence[str] | None = "c27a16d34a01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    preparation_status = sa.Enum(
        "PENDING",
        "PREPARED",
        "DEAD_LETTERED",
        name="eventpreparationstatus",
    )
    delivery_status = sa.Enum(
        "PENDING",
        "PROCESSING",
        "RETRY",
        "COMPLETED",
        "DEAD_LETTERED",
        name="eventhandlerdeliverystatus",
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(length=500), nullable=False),
        sa.Column("preparation_status", preparation_status, nullable=False),
        sa.Column("preparation_error", sa.Text(), nullable=True),
        sa.Column(
            "preparation_error_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(preparation_status = 'DEAD_LETTERED' "
            "AND preparation_error IS NOT NULL "
            "AND preparation_error_at IS NOT NULL) OR "
            "(preparation_status <> 'DEAD_LETTERED' "
            "AND preparation_error IS NULL "
            "AND preparation_error_at IS NULL)",
            name="ck_outbox_preparation_error_state",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "event_handler_deliveries",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("handler_name", sa.String(length=500), nullable=False),
        sa.Column("status", delivery_status, nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_delivery_attempt_count",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["outbox_events.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "event_id",
            "handler_name",
            name="uq_delivery_event_handler",
        ),
    )


def downgrade() -> None:
    op.drop_table("event_handler_deliveries")
    op.drop_table("outbox_events")
    postgresql.ENUM(name="eventhandlerdeliverystatus").drop(
        op.get_bind(), checkfirst=True
    )
    postgresql.ENUM(name="eventpreparationstatus").drop(
        op.get_bind(), checkfirst=True
    )
