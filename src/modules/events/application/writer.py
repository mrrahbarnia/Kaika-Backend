from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DomainEvent

from ..infrastructure.repository import PostgresEventRepo
from .messages import OutboxMessage
from .registry import event_type_for
from .serialization import serialize_envelope


class OutboxWriter:
    def __init__(self, repo: PostgresEventRepo) -> None:
        self._repo = repo

    async def write(
        self,
        *,
        session: AsyncSession,
        events: Iterable[DomainEvent],
        schema_version: int,
    ) -> None:
        if schema_version < 1:
            raise ValueError("schema_version must be positive")

        messages = [
            OutboxMessage(
                event_type=event_type_for(type(event)),
                payload=serialize_envelope(event, schema_version=schema_version),
                occurred_at=event.occurred_at,
            )
            for event in events
        ]
        if messages:
            await self._repo.add(session=session, messages=messages)
