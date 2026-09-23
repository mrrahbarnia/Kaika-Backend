from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import JSONB

from src.shared.infra import BaseModel

from .. import domain


class NotificationMessageModel(BaseModel):
    __tablename__ = "notification_messages"
    __table_args__ = (
        sa.CheckConstraint(
            "(origin = 'AUTOMATED' AND recipient_id IS NOT NULL "
            "AND source_event_id IS NOT NULL AND "
            "((title IS NULL AND body IS NULL) OR "
            "(title IS NOT NULL AND body IS NOT NULL))) OR "
            "(origin = 'ADMIN' AND recipient_id IS NULL "
            "AND source_event_id IS NULL AND title IS NOT NULL "
            "AND body IS NOT NULL)",
            name="ck_notification_message_origin",
        ),
        sa.CheckConstraint(
            "(action_status IS NULL AND action_entity_id IS NULL) OR "
            "(action_status IS NOT NULL AND action_entity_id IS NOT NULL)",
            name="ck_notification_message_action_pair",
        ),
        sa.UniqueConstraint(
            "source_event_id",
            "recipient_id",
            name="uq_notification_source_recipient",
        ),
        sa.Index(
            "ix_notification_personal_page",
            "recipient_id",
            sa.column("published_at", sa.DateTime(timezone=True)).desc(),
            sa.column("id", sa.Uuid(as_uuid=True)).desc(),
            postgresql_where=sa.text("recipient_id IS NOT NULL"),
        ),
        sa.Index(
            "uq_notification_action_lookup",
            "action_entity_id",
            "kind",
            unique=True,
            postgresql_where=sa.text("action_entity_id IS NOT NULL"),
        ),
    )

    id: so.Mapped[domain.NotificationId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    kind: so.Mapped[str] = so.mapped_column(sa.String(100))
    origin: so.Mapped[domain.NotificationOrigin] = so.mapped_column(
        sa.Enum(domain.NotificationOrigin)
    )
    recipient_id: so.Mapped[domain.RecipientId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
    )
    source_event_id: so.Mapped[UUID | None] = so.mapped_column(sa.Uuid(as_uuid=True))
    title: so.Mapped[str | None] = so.mapped_column(sa.String(120))
    body: so.Mapped[str | None] = so.mapped_column(sa.Text)
    metadata_: so.Mapped[dict[str, Any]] = so.mapped_column("metadata", JSONB)
    published_at: so.Mapped[datetime]
    action_status: so.Mapped[str | None] = so.mapped_column(sa.String(50))
    action_entity_id: so.Mapped[UUID | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )


class NotificationReadReceiptModel(BaseModel):
    __tablename__ = "notification_read_receipts"

    notification_id: so.Mapped[domain.NotificationId] = so.mapped_column(
        sa.ForeignKey("notification_messages.id", ondelete="CASCADE"), primary_key=True
    )
    recipient_id: so.Mapped[domain.RecipientId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    read_at: so.Mapped[datetime]


class NotificationCampaignModel(BaseModel):
    __tablename__ = "notification_campaigns"
    __table_args__ = (
        sa.CheckConstraint(
            "processed_sms_count >= 0 AND attempt_count >= 0",
            name="ck_notification_campaign_counts",
        ),
        sa.Index(
            "ix_notification_campaign_page",
            sa.column("snapshot_at", sa.DateTime(timezone=True)).desc(),
            sa.column("id", sa.Uuid(as_uuid=True)).desc(),
        ),
        sa.Index(
            "ix_notification_campaign_jobs_available",
            "next_attempt_at",
            "id",
            postgresql_where=sa.text("status IN ('PENDING', 'RETRY')"),
        ),
        sa.Index(
            "ix_notification_campaign_jobs_processing",
            "updated_at",
            "id",
            postgresql_where=sa.text("status = 'PROCESSING'"),
        ),
    )

    id: so.Mapped[domain.CampaignId] = so.mapped_column(
        sa.ForeignKey("notification_messages.id", ondelete="CASCADE"), primary_key=True
    )
    audience_kind: so.Mapped[domain.AudienceKind] = so.mapped_column(
        sa.Enum(domain.AudienceKind)
    )
    status: so.Mapped[domain.CampaignStatus] = so.mapped_column(
        sa.Enum(domain.CampaignStatus)
    )
    snapshot_at: so.Mapped[datetime]
    next_attempt_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    recipient_cursor: so.Mapped[UUID | None] = so.mapped_column(
        sa.Uuid(as_uuid=True), default=None
    )
    processed_sms_count: so.Mapped[int] = so.mapped_column(default=0)
    attempt_count: so.Mapped[int] = so.mapped_column(default=0)
    completed_at: so.Mapped[datetime | None] = so.mapped_column(default=None)
    last_error: so.Mapped[str | None] = so.mapped_column(sa.Text, default=None)
    last_error_at: so.Mapped[datetime | None] = so.mapped_column(default=None)


class NotificationCampaignChannelModel(BaseModel):
    __tablename__ = "notification_campaign_channels"
    __table_args__ = (
        sa.Index("ix_notification_campaign_channel", "channel", "campaign_id"),
    )

    campaign_id: so.Mapped[domain.CampaignId] = so.mapped_column(
        sa.ForeignKey("notification_campaigns.id", ondelete="CASCADE"), primary_key=True
    )
    channel: so.Mapped[domain.NotificationChannel] = so.mapped_column(
        sa.Enum(domain.NotificationChannel), primary_key=True
    )
