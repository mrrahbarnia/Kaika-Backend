from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import types
from ..application.messages import DeliveryRecord, OutboxMessage, OutboxRecord
from .db_models import EventHandlerDelivery, OutboxEvent


class PostgresEventRepo:
    async def add(
        self,
        *,
        session: AsyncSession,
        messages: Sequence[OutboxMessage],
    ) -> None:
        if not messages:
            return

        now = datetime.now(UTC)
        statement = sa.insert(OutboxEvent).values(
            [
                {
                    OutboxEvent.event_type: message.event_type,
                    OutboxEvent.payload: message.payload,
                    OutboxEvent.occurred_at: message.occurred_at,
                    OutboxEvent.preparation_status: types.EventPreparationStatus.PENDING,
                    OutboxEvent.created_at: now,
                    OutboxEvent.updated_at: now,
                }
                for message in messages
            ]
        )
        await session.execute(statement)

    async def claim_unprepared_events(
        self,
        *,
        session: AsyncSession,
        db_lock: DBLock,
        batch_size: int,
        now: datetime,
        leased_until: datetime,
    ) -> list[OutboxRecord]:
        delivery_exists = sa.exists().where(
            EventHandlerDelivery.event_id == OutboxEvent.id
        )
        claimable_events = (
            sa.select(OutboxEvent.id)
            .where(
                OutboxEvent.preparation_status == types.EventPreparationStatus.PENDING,
                sa.not_(delivery_exists),
                OutboxEvent.updated_at <= now,
            )
            .order_by(OutboxEvent.id)
            .limit(batch_size)
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            claimable_events = claimable_events.with_for_update(
                skip_locked=db_lock.skip_locked
            )
        update_statement = (
            sa.update(OutboxEvent)
            .where(OutboxEvent.id.in_(claimable_events))
            .values({OutboxEvent.updated_at: leased_until})
            .returning(OutboxEvent)
        )
        rows = (await session.scalars(update_statement)).all()
        return [
            OutboxRecord(
                id=row.id,
                event_type=row.event_type,
                payload=row.payload,
                occurred_at=row.occurred_at,
                claimed_at=row.updated_at,
            )
            for row in rows
        ]

    async def create_deliveries(
        self,
        *,
        session: AsyncSession,
        db_lock: DBLock,
        event_id: types.EventId,
        claimed_at: datetime,
        handler_names: Sequence[str],
        now: datetime,
    ) -> bool:
        delivery_exists = sa.exists().where(
            EventHandlerDelivery.event_id == OutboxEvent.id
        )
        select_statement = sa.select(OutboxEvent.id).where(
            sa.and_(
                OutboxEvent.id == event_id,
                OutboxEvent.preparation_status == types.EventPreparationStatus.PENDING,
                OutboxEvent.updated_at == claimed_at,
                sa.not_(delivery_exists),
            )
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            select_statement = select_statement.with_for_update(
                skip_locked=db_lock.skip_locked
            )

        selected_event_id = await session.scalar(select_statement)
        if selected_event_id is None:
            return False

        if handler_names:
            insert_statement = pg_insert(EventHandlerDelivery).values(
                [
                    {
                        EventHandlerDelivery.event_id: event_id,
                        EventHandlerDelivery.handler_name: handler_name,
                        EventHandlerDelivery.status: types.EventHandlerDeliveryStatus.PENDING,
                        EventHandlerDelivery.attempt_count: 0,
                        EventHandlerDelivery.next_attempt_at: now,
                        EventHandlerDelivery.updated_at: now,
                    }
                    for handler_name in handler_names
                ]
            )
            await session.execute(
                insert_statement.on_conflict_do_nothing(
                    constraint="uq_delivery_event_handler"
                )
            )
        update_statement = (
            sa.update(OutboxEvent)
            .where(
                sa.and_(
                    OutboxEvent.id == event_id,
                    OutboxEvent.preparation_status
                    == types.EventPreparationStatus.PENDING,
                    OutboxEvent.updated_at == claimed_at,
                )
            )
            .values(
                {
                    OutboxEvent.preparation_status: types.EventPreparationStatus.PREPARED,
                    OutboxEvent.preparation_error: None,
                    OutboxEvent.preparation_error_at: None,
                    OutboxEvent.updated_at: now,
                }
            )
        )
        await session.execute(update_statement)
        return True

    async def dead_letter_event(
        self,
        *,
        session: AsyncSession,
        db_lock: DBLock,
        event_id: types.EventId,
        claimed_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        delivery_exists = sa.exists().where(
            EventHandlerDelivery.event_id == OutboxEvent.id
        )
        select_statement = sa.select(OutboxEvent.id).where(
            sa.and_(
                OutboxEvent.id == event_id,
                OutboxEvent.preparation_status == types.EventPreparationStatus.PENDING,
                OutboxEvent.updated_at == claimed_at,
                sa.not_(delivery_exists),
            )
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            select_statement = select_statement.with_for_update(
                skip_locked=db_lock.skip_locked
            )

        selected_event_id = await session.scalar(select_statement)
        if selected_event_id is None:
            return False

        update_statement = (
            sa.update(OutboxEvent)
            .where(
                sa.and_(
                    OutboxEvent.id == event_id,
                    OutboxEvent.preparation_status
                    == types.EventPreparationStatus.PENDING,
                    OutboxEvent.updated_at == claimed_at,
                )
            )
            .values(
                {
                    OutboxEvent.preparation_status: types.EventPreparationStatus.DEAD_LETTERED,
                    OutboxEvent.preparation_error: error[-8000:],
                    OutboxEvent.preparation_error_at: now,
                    OutboxEvent.updated_at: now,
                }
            )
        )
        await session.execute(update_statement)
        return True

    async def claim_deliveries(
        self,
        *,
        session: AsyncSession,
        db_lock: DBLock,
        batch_size: int,
        now: datetime,
        stale_before: datetime,
    ) -> list[DeliveryRecord]:
        ready = sa.and_(
            EventHandlerDelivery.status.in_(
                (
                    types.EventHandlerDeliveryStatus.PENDING,
                    types.EventHandlerDeliveryStatus.RETRY,
                )
            ),
            EventHandlerDelivery.next_attempt_at <= now,
        )
        stale = sa.and_(
            EventHandlerDelivery.status == types.EventHandlerDeliveryStatus.PROCESSING,
            EventHandlerDelivery.updated_at <= stale_before,
        )
        claimable_deliveries = (
            sa.select(EventHandlerDelivery.id)
            .where(sa.or_(ready, stale))
            .order_by(
                EventHandlerDelivery.next_attempt_at,
                EventHandlerDelivery.id,
            )
            .limit(batch_size)
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            claimable_deliveries = claimable_deliveries.with_for_update(
                skip_locked=db_lock.skip_locked
            )

        update_statement = (
            sa.update(EventHandlerDelivery)
            .where(EventHandlerDelivery.id.in_(claimable_deliveries))
            .values(
                {
                    EventHandlerDelivery.status: types.EventHandlerDeliveryStatus.PROCESSING,
                    EventHandlerDelivery.attempt_count: EventHandlerDelivery.attempt_count
                    + 1,
                    EventHandlerDelivery.updated_at: now,
                }
            )
            .returning(EventHandlerDelivery)
        )
        rows = (await session.scalars(update_statement)).all()
        return [
            DeliveryRecord(
                id=row.id,
                event_id=row.event_id,
                handler_name=row.handler_name,
                attempt_count=row.attempt_count,
                claimed_at=row.updated_at,
            )
            for row in rows
        ]

    async def get_event(
        self,
        *,
        session: AsyncSession,
        event_id: types.EventId,
    ) -> OutboxRecord:
        statement = sa.select(OutboxEvent).where(OutboxEvent.id == event_id)
        row = await session.scalar(statement)
        if row is None:
            raise LookupError(f"outbox event {event_id} was not found")

        return OutboxRecord(
            id=row.id,
            event_type=row.event_type,
            payload=row.payload,
            occurred_at=row.occurred_at,
            claimed_at=row.updated_at,
        )

    async def complete_delivery(
        self,
        *,
        session: AsyncSession,
        delivery_id: types.DeliveryId,
        claimed_at: datetime,
        now: datetime,
    ) -> bool:
        statement = (
            sa.update(EventHandlerDelivery)
            .where(
                sa.and_(
                    EventHandlerDelivery.id == delivery_id,
                    EventHandlerDelivery.status
                    == types.EventHandlerDeliveryStatus.PROCESSING,
                    EventHandlerDelivery.updated_at == claimed_at,
                )
            )
            .values(
                {
                    EventHandlerDelivery.status: types.EventHandlerDeliveryStatus.COMPLETED,
                    EventHandlerDelivery.completed_at: now,
                    EventHandlerDelivery.last_error: None,
                    EventHandlerDelivery.last_error_at: None,
                    EventHandlerDelivery.updated_at: now,
                }
            )
            .returning(EventHandlerDelivery.id)
        )
        updated_id = await session.scalar(statement)
        return updated_id is not None

    async def retry_delivery(
        self,
        *,
        session: AsyncSession,
        delivery_id: types.DeliveryId,
        claimed_at: datetime,
        next_attempt_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        statement = (
            sa.update(EventHandlerDelivery)
            .where(
                sa.and_(
                    EventHandlerDelivery.id == delivery_id,
                    EventHandlerDelivery.status
                    == types.EventHandlerDeliveryStatus.PROCESSING,
                    EventHandlerDelivery.updated_at == claimed_at,
                )
            )
            .values(
                {
                    EventHandlerDelivery.status: types.EventHandlerDeliveryStatus.RETRY,
                    EventHandlerDelivery.next_attempt_at: next_attempt_at,
                    EventHandlerDelivery.last_error: error[-8000:],
                    EventHandlerDelivery.last_error_at: now,
                    EventHandlerDelivery.updated_at: now,
                }
            )
            .returning(EventHandlerDelivery.id)
        )
        updated_id = await session.scalar(statement)
        return updated_id is not None

    async def dead_letter_delivery(
        self,
        *,
        session: AsyncSession,
        delivery_id: types.DeliveryId,
        claimed_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        statement = (
            sa.update(EventHandlerDelivery)
            .where(
                sa.and_(
                    EventHandlerDelivery.id == delivery_id,
                    EventHandlerDelivery.status
                    == types.EventHandlerDeliveryStatus.PROCESSING,
                    EventHandlerDelivery.updated_at == claimed_at,
                )
            )
            .values(
                {
                    EventHandlerDelivery.status: types.EventHandlerDeliveryStatus.DEAD_LETTERED,
                    EventHandlerDelivery.completed_at: now,
                    EventHandlerDelivery.last_error: error[-8000:],
                    EventHandlerDelivery.last_error_at: now,
                    EventHandlerDelivery.updated_at: now,
                }
            )
            .returning(EventHandlerDelivery.id)
        )
        updated_id = await session.scalar(statement)
        return updated_id is not None

    async def replay_preparation(
        self,
        *,
        session: AsyncSession,
        event_id: types.EventId,
        now: datetime,
    ) -> bool:
        statement = (
            sa.update(OutboxEvent)
            .where(
                sa.and_(
                    OutboxEvent.id == event_id,
                    OutboxEvent.preparation_status
                    == types.EventPreparationStatus.DEAD_LETTERED,
                )
            )
            .values(
                {
                    OutboxEvent.preparation_status: types.EventPreparationStatus.PENDING,
                    OutboxEvent.preparation_error: None,
                    OutboxEvent.preparation_error_at: None,
                    OutboxEvent.updated_at: now,
                }
            )
            .returning(OutboxEvent.id)
        )
        updated_id = await session.scalar(statement)
        return updated_id is not None

    async def replay_deliveries(
        self,
        *,
        session: AsyncSession,
        event_id: types.EventId,
        handler_name: str | None,
        now: datetime,
    ) -> int:
        statement = (
            sa.update(EventHandlerDelivery)
            .where(
                sa.and_(
                    EventHandlerDelivery.event_id == event_id,
                    EventHandlerDelivery.status
                    == types.EventHandlerDeliveryStatus.DEAD_LETTERED,
                )
            )
            .values(
                {
                    EventHandlerDelivery.status: types.EventHandlerDeliveryStatus.RETRY,
                    EventHandlerDelivery.attempt_count: 0,
                    EventHandlerDelivery.next_attempt_at: now,
                    EventHandlerDelivery.completed_at: None,
                    EventHandlerDelivery.last_error: None,
                    EventHandlerDelivery.last_error_at: None,
                    EventHandlerDelivery.updated_at: now,
                }
            )
            .returning(EventHandlerDelivery.id)
        )
        if handler_name is not None:
            statement = statement.where(
                EventHandlerDelivery.handler_name == handler_name
            )
        replayed_ids = list((await session.scalars(statement)).all())
        return len(replayed_ids)
