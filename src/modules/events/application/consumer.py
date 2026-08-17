import traceback
from datetime import UTC, datetime, timedelta
from random import Random

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.const import DBLock

from ..infrastructure.repository import PostgresEventRepo
from ..types import EventId
from .bus import EventBus
from .context import EventHandlerContext
from .errors import EventRegistryError, EventSerializationError
from .messages import ConsumerRunResult, DeliveryRecord
from .registry import EventRegistry
from .retry import RetryPolicy


class EventConsumer:
    def __init__(
        self,
        *,
        repo: PostgresEventRepo,
        session_maker: async_sessionmaker[AsyncSession],
        redis_client: Redis,
        registry: EventRegistry,
        batch_size: int,
        lease_seconds: float,
        retry_policy: RetryPolicy,
        random: Random | None = None,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")

        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")

        self._repo = repo
        self._session_maker = session_maker
        self._bus = EventBus(
            registry,
            EventHandlerContext(
                session_maker=session_maker,
                redis_client=redis_client,
            ),
        )
        self._batch_size = batch_size
        self._lease_seconds = lease_seconds
        self._retry_policy = retry_policy
        self._random = random or Random()

    async def run_once(self) -> ConsumerRunResult:
        now = datetime.now(UTC)
        leased_until = now + timedelta(seconds=self._lease_seconds)
        stale_before = now - timedelta(seconds=self._lease_seconds)

        claim_lock = DBLock(is_active=True, skip_locked=True)
        exclusive_lock = DBLock(is_active=True)

        async with self._session_maker.begin() as session:
            events = await self._repo.claim_unprepared_events(
                session=session,
                db_lock=claim_lock,
                batch_size=self._batch_size,
                now=now,
                leased_until=leased_until,
            )

        prepared = 0
        dead_lettered_events = 0
        for event in events:
            try:
                handler_names = self._bus.handler_names_for(event)
                if not handler_names:
                    raise LookupError("event has no registered handlers")

                async with self._session_maker.begin() as session:
                    created = await self._repo.create_deliveries(
                        session=session,
                        db_lock=exclusive_lock,
                        event_id=event.id,
                        claimed_at=event.claimed_at,
                        handler_names=handler_names,
                        now=now,
                    )
                prepared += int(created)

            except (
                EventRegistryError,
                EventSerializationError,
                LookupError,
            ) as error:
                async with self._session_maker.begin() as session:
                    dead_lettered_event = await self._repo.dead_letter_event(
                        session=session,
                        db_lock=exclusive_lock,
                        event_id=event.id,
                        claimed_at=event.claimed_at,
                        error=str(error),
                        now=now,
                    )
                dead_lettered_events += int(dead_lettered_event)

        async with self._session_maker.begin() as session:
            deliveries = await self._repo.claim_deliveries(
                session=session,
                db_lock=claim_lock,
                batch_size=self._batch_size,
                now=now,
                stale_before=stale_before,
            )

        completed = 0
        retried = 0
        dead_lettered_deliveries = 0
        for delivery in deliveries:
            outcome = await self._consume(
                delivery,
                now=now,
            )
            if outcome == "completed":
                completed += 1
            elif outcome == "retried":
                retried += 1
            elif outcome == "dead_lettered":
                dead_lettered_deliveries += 1

        return ConsumerRunResult(
            prepared_events=prepared,
            dead_lettered_events=dead_lettered_events,
            completed_deliveries=completed,
            retried_deliveries=retried,
            dead_lettered_deliveries=dead_lettered_deliveries,
        )

    async def replay_preparation(self, *, event_id: EventId) -> bool:
        async with self._session_maker.begin() as session:
            return await self._repo.replay_preparation(
                session=session,
                event_id=event_id,
                now=datetime.now(UTC),
            )

    async def replay_deliveries(
        self, *, event_id: EventId, handler_name: str | None = None
    ) -> int:
        async with self._session_maker.begin() as session:
            return await self._repo.replay_deliveries(
                session=session,
                event_id=event_id,
                handler_name=handler_name,
                now=datetime.now(UTC),
            )

    async def _consume(
        self,
        delivery: DeliveryRecord,
        *,
        now: datetime,
    ) -> str:
        try:
            async with self._session_maker.begin() as session:
                event = await self._repo.get_event(
                    session=session,
                    event_id=delivery.event_id,
                )
            await self._bus.dispatch_to(event, delivery.handler_name)

        except Exception as error:
            return await self._handle_failure(
                delivery,
                error=error,
                now=now,
            )

        async with self._session_maker.begin() as session:
            accepted = await self._repo.complete_delivery(
                session=session,
                delivery_id=delivery.id,
                claimed_at=delivery.claimed_at,
                now=now,
            )
        return "completed" if accepted else "stale"

    async def _handle_failure(
        self,
        delivery: DeliveryRecord,
        *,
        error: Exception,
        now: datetime,
    ) -> str:
        error_details = "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )[-8000:]

        if delivery.attempt_count >= self._retry_policy.max_attempts:
            async with self._session_maker.begin() as session:
                accepted = await self._repo.dead_letter_delivery(
                    session=session,
                    delivery_id=delivery.id,
                    claimed_at=delivery.claimed_at,
                    error=error_details,
                    now=now,
                )
            return "dead_lettered" if accepted else "stale"

        delay = self._retry_policy.delay_seconds(
            attempt_count=delivery.attempt_count,
            random=self._random,
        )
        async with self._session_maker.begin() as session:
            accepted = await self._repo.retry_delivery(
                session=session,
                delivery_id=delivery.id,
                claimed_at=delivery.claimed_at,
                next_attempt_at=now + timedelta(seconds=delay),
                error=error_details,
                now=now,
            )
        return "retried" if accepted else "stale"
