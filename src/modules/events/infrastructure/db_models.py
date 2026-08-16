from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import BIGINT, JSONB

from src.shared.infra import BaseModel

from .. import types


class OutboxEvent(BaseModel):
    __tablename__ = "outbox_events"
    __table_args__ = (
        sa.CheckConstraint(
            "(preparation_status = 'DEAD_LETTERED' "
            "AND preparation_error IS NOT NULL "
            "AND preparation_error_at IS NOT NULL) OR "
            "(preparation_status <> 'DEAD_LETTERED' "
            "AND preparation_error IS NULL "
            "AND preparation_error_at IS NULL)",
            name="ck_outbox_preparation_error_state",
        ),
        sa.Index(
            "ix_outbox_events_pending_preparation",
            "updated_at",
            "id",
            postgresql_where=sa.text("preparation_status = 'PENDING'"),
        ),
    )

    id: so.Mapped[types.EventId] = so.mapped_column(
        BIGINT, primary_key=True, autoincrement=True
    )
    payload: so.Mapped[dict[str, Any]] = so.mapped_column(JSONB)
    occurred_at: so.Mapped[datetime]
    event_type: so.Mapped[str] = so.mapped_column(sa.String(500))
    preparation_status: so.Mapped[types.EventPreparationStatus] = so.mapped_column(
        sa.Enum(types.EventPreparationStatus),
        default=types.EventPreparationStatus.PENDING,
    )
    preparation_error: so.Mapped[str | None] = so.mapped_column(
        sa.Text,
        default=None,
    )
    preparation_error_at: so.Mapped[datetime | None] = so.mapped_column(default=None)
    created_at: so.Mapped[datetime] = so.mapped_column(
        default_factory=lambda: datetime.now(tz=UTC)
    )
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default_factory=lambda: datetime.now(tz=UTC),
        onupdate=lambda: datetime.now(tz=UTC),
    )


class EventHandlerDelivery(BaseModel):
    __tablename__ = "event_handler_deliveries"
    __table_args__ = (
        sa.UniqueConstraint(
            "event_id", "handler_name", name="uq_delivery_event_handler"
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_delivery_attempt_count"),
        sa.Index(
            "ix_event_handler_deliveries_available",
            "next_attempt_at",
            "id",
            postgresql_where=sa.text("status IN ('PENDING', 'RETRY')"),
        ),
        sa.Index(
            "ix_event_handler_deliveries_expired_processing",
            "updated_at",
            "id",
            postgresql_where=sa.text("status = 'PROCESSING'"),
        ),
    )

    id: so.Mapped[types.DeliveryId] = so.mapped_column(
        BIGINT, primary_key=True, autoincrement=True, init=False
    )
    event_id: so.Mapped[types.EventId] = so.mapped_column(
        sa.ForeignKey(f"{OutboxEvent.__tablename__}.id", ondelete="CASCADE")
    )
    handler_name: so.Mapped[str] = so.mapped_column(sa.String(500))
    status: so.Mapped[types.EventHandlerDeliveryStatus] = so.mapped_column(
        sa.Enum(types.EventHandlerDeliveryStatus),
        default=types.EventHandlerDeliveryStatus.PENDING,
    )
    attempt_count: so.Mapped[int] = so.mapped_column(default=0)
    next_attempt_at: so.Mapped[datetime] = so.mapped_column(
        default_factory=lambda: datetime.now(tz=UTC)
    )
    completed_at: so.Mapped[datetime | None] = so.mapped_column(default=None)
    last_error: so.Mapped[str | None] = so.mapped_column(sa.Text, default=None)
    last_error_at: so.Mapped[datetime | None] = so.mapped_column(default=None)
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default_factory=lambda: datetime.now(tz=UTC),
        onupdate=lambda: datetime.now(tz=UTC),
    )
