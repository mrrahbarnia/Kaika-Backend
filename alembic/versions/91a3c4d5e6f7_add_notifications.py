"""add notifications

Revision ID: 91a3c4d5e6f7
Revises: 7c91e4a62f30
Create Date: 2026-08-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "91a3c4d5e6f7"
down_revision: str | Sequence[str] | None = "7c91e4a62f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "identity_accounts",
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE identity_accounts SET activated_at = updated_at "
        "WHERE status = 'ACTIVE'"
    )

    op.create_table(
        "notification_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "ACHIEVEMENT_EARNED",
                "FROZEN_DAYS_REFILLED",
                "COUNSELOR_INVITATION_RECEIVED",
                "COUNSELOR_INVITATION_ANSWERED",
                "ADMIN_BROADCAST",
                name="notificationkind",
            ),
            nullable=False,
        ),
        sa.Column(
            "origin",
            sa.Enum("AUTOMATED", "ADMIN", name="notificationorigin"),
            nullable=False,
        ),
        sa.Column("recipient_id", sa.Uuid(), nullable=True),
        sa.Column("source_event_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(origin = 'AUTOMATED' AND recipient_id IS NOT NULL "
            "AND source_event_id IS NOT NULL) OR "
            "(origin = 'ADMIN' AND recipient_id IS NULL "
            "AND source_event_id IS NULL)",
            name="ck_notification_message_origin",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_event_id", name="uq_notification_messages_source_event_id"
        ),
    )
    op.create_index(
        op.f("ix_notification_messages_recipient_id"),
        "notification_messages",
        ["recipient_id"],
        unique=False,
    )
    op.create_index(
        "ix_notification_personal_page",
        "notification_messages",
        ["recipient_id", sa.text("published_at DESC"), sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("recipient_id IS NOT NULL"),
    )

    op.create_table(
        "notification_campaigns",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "audience_kind",
            sa.Enum("ALL_ACTIVE", name="audiencekind"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "PROCESSING",
                "RETRY",
                "COMPLETED",
                "FAILED",
                name="campaignstatus",
            ),
            nullable=False,
        ),
        sa.Column("snapshot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recipient_cursor", sa.Uuid(), nullable=True),
        sa.Column("processed_sms_count", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "processed_sms_count >= 0 AND attempt_count >= 0",
            name="ck_notification_campaign_counts",
        ),
        sa.ForeignKeyConstraint(
            ["id"], ["notification_messages.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notification_campaign_page",
        "notification_campaigns",
        [sa.text("snapshot_at DESC"), sa.text("id DESC")],
        unique=False,
    )
    op.create_index(
        "ix_notification_campaign_jobs_available",
        "notification_campaigns",
        ["next_attempt_at", "id"],
        unique=False,
        postgresql_where=sa.text("status IN ('PENDING', 'RETRY')"),
    )
    op.create_index(
        "ix_notification_campaign_jobs_processing",
        "notification_campaigns",
        ["updated_at", "id"],
        unique=False,
        postgresql_where=sa.text("status = 'PROCESSING'"),
    )

    op.create_table(
        "notification_campaign_channels",
        sa.Column("campaign_id", sa.Uuid(), nullable=False),
        sa.Column(
            "channel",
            sa.Enum("SYSTEM", "SMS", name="notificationchannel"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["campaign_id"], ["notification_campaigns.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("campaign_id", "channel"),
    )
    op.create_index(
        "ix_notification_campaign_channel",
        "notification_campaign_channels",
        ["channel", "campaign_id"],
        unique=False,
    )

    op.create_table(
        "notification_read_receipts",
        sa.Column("notification_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["notification_id"], ["notification_messages.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("notification_id", "recipient_id"),
    )


def downgrade() -> None:
    op.drop_table("notification_read_receipts")
    op.drop_index(
        "ix_notification_campaign_channel",
        table_name="notification_campaign_channels",
    )
    op.drop_table("notification_campaign_channels")
    op.drop_index(
        "ix_notification_campaign_jobs_processing",
        table_name="notification_campaigns",
    )
    op.drop_index(
        "ix_notification_campaign_jobs_available",
        table_name="notification_campaigns",
    )
    op.drop_index(
        "ix_notification_campaign_page",
        table_name="notification_campaigns",
    )
    op.drop_table("notification_campaigns")
    op.execute("DROP TYPE notificationchannel")
    op.drop_index(
        "ix_notification_personal_page", table_name="notification_messages"
    )
    op.drop_index(
        op.f("ix_notification_messages_recipient_id"),
        table_name="notification_messages",
    )
    op.drop_table("notification_messages")
    op.execute("DROP TYPE campaignstatus")
    op.execute("DROP TYPE audiencekind")
    op.execute("DROP TYPE notificationorigin")
    op.execute("DROP TYPE notificationkind")
    op.drop_column("identity_accounts", "activated_at")
