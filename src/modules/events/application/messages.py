from dataclasses import dataclass
from datetime import datetime
from typing import Any

from src.shared.const import DomainEvent

from ..types import DeliveryId, EventId
from .registry_types import EventHandler


@dataclass(frozen=True, kw_only=True)
class OutboxMessage:
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime


@dataclass(frozen=True, kw_only=True)
class OutboxRecord:
    id: EventId
    event_type: str
    payload: dict[str, Any]
    occurred_at: datetime
    claimed_at: datetime  # Fencing time stamp


@dataclass(frozen=True, kw_only=True)
class DeliveryRecord:
    id: DeliveryId
    event_id: EventId
    handler_name: str
    attempt_count: int
    claimed_at: datetime


@dataclass(frozen=True, kw_only=True)
class RegisteredHandler:
    event_cls: type[DomainEvent]
    event_type: str
    schema_version: int
    handler_name: str
    callback: "EventHandler"


@dataclass(frozen=True, kw_only=True)
class ConsumerRunResult:
    prepared_events: int = 0
    dead_lettered_events: int = 0
    completed_deliveries: int = 0
    retried_deliveries: int = 0
    dead_lettered_deliveries: int = 0
