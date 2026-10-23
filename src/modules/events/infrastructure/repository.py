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
        """
        INSERT INTO outbox_events (event_type, payload, occurred_at, preparation_status, created_at, updated_at)
        VALUES (:event_type, :payload, :occurred_at, 'PENDING', :now, :now), ...;
        """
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
        """
        [SELECT set_config('lock_timeout', :timeout, true);]

        UPDATE outbox_events
        SET updated_at = :leased_until
        WHERE outbox_events.id IN (
            SELECT outbox_events.id
            FROM outbox_events
            WHERE outbox_events.preparation_status = 'PENDING'
              AND NOT EXISTS (
                  SELECT 1 FROM event_handler_deliveries
                  WHERE event_handler_deliveries.event_id = outbox_events.id
              )
              AND outbox_events.updated_at <= :now
            ORDER BY outbox_events.id
            LIMIT :batch_size
            [FOR UPDATE SKIP LOCKED]
        )
        RETURNING outbox_events.*;
        """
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
        """
        [SELECT set_config('lock_timeout', :timeout, true);]

        SELECT outbox_events.id
        FROM outbox_events
        WHERE outbox_events.id = :event_id
          AND outbox_events.preparation_status = 'PENDING'
          AND outbox_events.updated_at = :claimed_at
          AND NOT EXISTS (
              SELECT 1 FROM event_handler_deliveries
              WHERE event_handler_deliveries.event_id = outbox_events.id
          )
        [FOR UPDATE SKIP LOCKED];

        INSERT INTO event_handler_deliveries (event_id, handler_name, status, attempt_count, next_attempt_at, updated_at)
        VALUES (:event_id, :handler_name, 'PENDING', 0, :now, :now), ...
        ON CONFLICT ON CONSTRAINT uq_delivery_event_handler DO NOTHING;

        UPDATE outbox_events
        SET preparation_status = 'PREPARED',
            preparation_error = NULL,
            preparation_error_at = NULL,
            updated_at = :now
        WHERE outbox_events.id = :event_id
          AND outbox_events.preparation_status = 'PENDING'
          AND outbox_events.updated_at = :claimed_at;
        """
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
        """
        [SELECT set_config('lock_timeout', :timeout, true);]

        SELECT outbox_events.id
        FROM outbox_events
        WHERE outbox_events.id = :event_id
          AND outbox_events.preparation_status = 'PENDING'
          AND outbox_events.updated_at = :claimed_at
          AND NOT EXISTS (
              SELECT 1 FROM event_handler_deliveries
              WHERE event_handler_deliveries.event_id = outbox_events.id
          )
        [FOR UPDATE SKIP LOCKED];

        UPDATE outbox_events
        SET preparation_status = 'DEAD_LETTERED',
            preparation_error = :error,
            preparation_error_at = :now,
            updated_at = :now
        WHERE outbox_events.id = :event_id
          AND outbox_events.preparation_status = 'PENDING'
          AND outbox_events.updated_at = :claimed_at;
        """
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
        """
        [SELECT set_config('lock_timeout', :timeout, true);]

        UPDATE event_handler_deliveries
        SET status = 'PROCESSING',
            attempt_count = attempt_count + 1,
            updated_at = :now
        WHERE event_handler_deliveries.id IN (
            SELECT event_handler_deliveries.id
            FROM event_handler_deliveries
            WHERE (
                (status IN ('PENDING', 'RETRY') AND next_attempt_at <= :now)
                OR (status = 'PROCESSING' AND updated_at <= :stale_before)
            )
            ORDER BY next_attempt_at, id
            LIMIT :batch_size
            [FOR UPDATE SKIP LOCKED]
        )
        RETURNING event_handler_deliveries.*;
        """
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
        """
        SELECT outbox_events.*
        FROM outbox_events
        WHERE outbox_events.id = :event_id;
        """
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
        """
        UPDATE event_handler_deliveries
        SET status = 'COMPLETED',
            completed_at = :now,
            last_error = NULL,
            last_error_at = NULL,
            updated_at = :now
        WHERE event_handler_deliveries.id = :delivery_id
          AND event_handler_deliveries.status = 'PROCESSING'
          AND event_handler_deliveries.updated_at = :claimed_at
        RETURNING event_handler_deliveries.id;
        """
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
        """
        UPDATE event_handler_deliveries
        SET status = 'RETRY',
            next_attempt_at = :next_attempt_at,
            last_error = :error,
            last_error_at = :now,
            updated_at = :now
        WHERE event_handler_deliveries.id = :delivery_id
          AND event_handler_deliveries.status = 'PROCESSING'
          AND event_handler_deliveries.updated_at = :claimed_at
        RETURNING event_handler_deliveries.id;
        """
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
        """
        UPDATE event_handler_deliveries
        SET status = 'DEAD_LETTERED',
            completed_at = :now,
            last_error = :error,
            last_error_at = :now,
            updated_at = :now
        WHERE event_handler_deliveries.id = :delivery_id
          AND event_handler_deliveries.status = 'PROCESSING'
          AND event_handler_deliveries.updated_at = :claimed_at
        RETURNING event_handler_deliveries.id;
        """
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
        """
        UPDATE outbox_events
        SET preparation_status = 'PENDING',
            preparation_error = NULL,
            preparation_error_at = NULL,
            updated_at = :now
        WHERE outbox_events.id = :event_id
          AND outbox_events.preparation_status = 'DEAD_LETTERED'
        RETURNING outbox_events.id;
        """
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
        """
        UPDATE event_handler_deliveries
        SET status = 'RETRY',
            attempt_count = 0,
            next_attempt_at = :now,
            completed_at = NULL,
            last_error = NULL,
            last_error_at = NULL,
            updated_at = :now
        WHERE event_handler_deliveries.event_id = :event_id
          AND event_handler_deliveries.status = 'DEAD_LETTERED'
          [AND event_handler_deliveries.handler_name = :handler_name]
        RETURNING event_handler_deliveries.id;
        """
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
