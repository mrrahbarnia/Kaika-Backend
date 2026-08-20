# Events Module

## Status

Authoritative specification and usage guide for Kaika's PostgreSQL Outbox, event
registry, and event worker. Changes to event persistence, registration, delivery,
retry, replay, or worker behavior must preserve this document unless the project
owner explicitly changes the contract.

## Responsibility

Events provides durable, asynchronous communication between bounded contexts in
the modular monolith. It:

- writes collected domain events to PostgreSQL in the producer's transaction;
- discovers and registers typed event handlers;
- creates one independently tracked delivery per registered handler;
- reconstructs typed event dataclasses from JSONB payloads;
- retries failed deliveries with bounded exponential backoff and jitter;
- recovers work abandoned by crashed workers;
- retains terminal failures for diagnosis and supports deliberate replay.

Events does not own business rules, aggregates, or domain invariants. It therefore
has no domain layer. Its application layer owns serialization, registration,
dispatch, retry calculation, and consumer orchestration. Its infrastructure layer
owns PostgreSQL mappings and queries. Its entrypoint layer owns the dedicated
worker process and handler-module discovery.

Events application failures inherit the shared behavior-only `MessageError`, not
`DomainError`, and define stable human-readable default messages. This preserves the
same layer distinction used by business contexts even though Events has no domain
error family.

Events is not a message broker. It does not use Redis or an in-memory queue for
durability, and workers must not be started from FastAPI lifespan.

## Public Contracts and Module Boundaries

A producer-exported event dataclass is a public integration contract. Another
bounded context may import that event class solely to register a typed handler.
This exception does not permit importing the producer's aggregates, value objects,
domain services, repositories, ORM mappings, or other implementation details.

Event contracts must contain every fact a consumer needs. A handler must never
query the producing context's tables to complete an event payload.

Each handler belongs to the consuming bounded context and normally lives in:

```text
src/modules/<context>/application/event_handlers.py
```

or an `application/event_handlers/` package. The module must export no environment
configuration for discovery; the worker finds and imports these locations itself.

## Defining and Producing Events

Domain events are immutable, keyword-only dataclasses derived from `DomainEvent`:

```python
from dataclasses import dataclass

from src.shared.const import DomainEvent

from .types import RoomId, UserId


@dataclass(frozen=True, kw_only=True)
class UserJoinedStudyRoom(DomainEvent):
    room_id: RoomId
    user_id: UserId
```

`DomainEvent` supplies a UUIDv7 `event_id` using `uuid6.uuid7()` and a timezone-aware
UTC `occurred_at`. Event names describe completed facts, not commands. Producers
must deliberately export event contracts through their package public API.

An application use case mutates its aggregate, persists the aggregate, collects
its events, and writes those events using the same `AsyncSession` and transaction:

```python
async with session_maker.begin() as session:
    room.join_open(user_id=user_id, at=now)
    await room_repo.save(session=session, room=room)
    await outbox_writer.write(
        session=session,
        events=room.collect_events(),
        schema_version=1,
    )
```

The application service owns the transaction. `OutboxWriter` must not commit and
must not receive a separate session. If aggregate persistence fails, Outbox inserts
roll back; if Outbox insertion fails, aggregate changes roll back.

Domain code only records facts through the aggregate's `_record(...)` mechanism.
It must not serialize events, call `OutboxWriter`, access PostgreSQL, or dispatch
handlers.

## Event Identity and Envelope

The persisted event type is derived automatically:

```text
<event class module>:<event class qualified name>
```

For example:

```text
src.modules.study.domain.events:UserJoinedStudyRoom
```

Do not add a manually maintained `event_type` field to an event class. Event
classes must be declared at module scope so their qualified names remain stable.

The JSONB envelope has three reserved fields:

```json
{
  "event_id": "019...",
  "schema_version": 1,
  "data": {
    "room_id": "019...",
    "user_id": "019..."
  }
}
```

The UUIDv7 `event_id` identifies the domain fact across retries and consumers. The
Outbox table's BIGINT `id` is only an internal, append-friendly database identity.
`occurred_at` is stored in its own column. Serialization supports JSON-compatible
representations of UUIDs, timezone-aware datetimes, string enums, collections, and
nested dataclasses. Deserialization validates the envelope and reconstructs the
registered event class.

`schema_version` starts at 1 and is part of the event contract. Payload evolution
should remain backward compatible when possible. A worker distinguishes an unknown
event type from a known event type with an unsupported schema version.

## Registering Handlers

An event contract that intentionally has no consumer is registered explicitly with
`register_event(EventClass)`. This lets the worker validate and mark its Outbox row
prepared without inventing a no-op delivery. Adding a real handler later requires no
producer change. Handler registration also registers the event contract
automatically.

Register an async handler by passing only its event class:

```python
from src.modules.events import EventHandlerContext, register_handler
from src.modules.study.domain import UserJoinedStudyRoom


@register_handler(UserJoinedStudyRoom)
async def award_room_join_xp(
    event: UserJoinedStudyRoom,
    context: EventHandlerContext,
) -> None:
    async with context.session_maker.begin() as session:
        ...
```

The registry derives the handler identity automatically:

```text
<handler module>:<handler qualified name>
```

It validates at startup that the handler:

- is asynchronous;
- accepts exactly two arguments: event and context;
- annotates the first argument with exactly the registered event class;
- annotates the second argument with exactly `EventHandlerContext`;
- explicitly returns `None`;
- does not duplicate an existing handler identity for the same contract.

Multiple handlers may register for one event. Their delivery state is independent,
so one handler may complete while another retries or becomes dead-lettered.

### Handler context

`EventHandlerContext` is an immutable Events application contract. It contains the
shared `async_sessionmaker[AsyncSession]` and the process-scoped asynchronous Redis
client. Every handler can create and own its database transaction without importing
a global session maker, and bounded contexts can inject the shared Redis client into
their own infrastructure adapters:

```python
async with context.session_maker.begin() as session:
    ...

otp_store = RedisOTPStore(redis=context.redis_client, ...)
```

The context belongs to Events, not `src.shared`, because it exists specifically for
event dispatch. PostgreSQL and Redis are approved shared infrastructure dependencies
for handlers. The worker creates one Redis client and connection pool for its process,
passes that client through every handler context, and closes it during graceful
shutdown. Handlers must not close the shared client. Each bounded context remains
responsible for its own Redis adapter, key namespace, serialization, expiry rules,
and failure handling.

Do not turn the context into a general service locator or add bounded-context
repositories and services. Additional shared infrastructure such as S3 must pass the
normal approval gate and should be added only when it is demonstrably universal to
event handlers.

The context exposes a session maker rather than a live session. Each handler opens
its own transaction so its idempotency guard and state change commit or roll back
together, independently of other handlers and delivery acknowledgement.

Moving or renaming an event class changes its derived event type. Preserve existing
records with an explicit alias loaded during worker startup:

```python
from src.modules.events import register_event_alias

from .events import UserJoinedStudyRoom


register_event_alias(
    "old.study.events:UserJoinedStudyRoom",
    UserJoinedStudyRoom,
    schema_version=1,
)
```

Moving or renaming a handler also changes its identity. Existing non-terminal
delivery rows retain the old name, so handler renames require an explicit deployment
strategy before removing the old callable.

## Persistence Model

### `outbox_events`

The append-oriented Outbox stores:

- an internal auto-incrementing BIGINT primary key;
- the derived event type;
- the JSONB envelope;
- the event occurrence timestamp;
- preparation status and preparation failure details;
- creation and update timestamps.

Preparation statuses are:

- `PENDING`: available for registry resolution and delivery creation;
- `PREPARED`: handler delivery rows were created;
- `DEAD_LETTERED`: the envelope, event contract, or handler registration could not
  be prepared.

Preparation errors exist only for dead-lettered Outbox rows. Manual preparation
replay clears the previous error and returns the event to `PENDING`.

### `event_handler_deliveries`

Each row represents one event-handler pair and stores:

- an internal auto-incrementing BIGINT primary key;
- Outbox event ID and derived handler name;
- status and attempt count;
- next eligible attempt time;
- completion time;
- latest error and error time;
- update timestamp used for lease recovery and fencing.

Delivery statuses are:

- `PENDING`: created and ready for its first attempt;
- `PROCESSING`: claimed by a worker;
- `RETRY`: failed but eligible for another bounded attempt;
- `COMPLETED`: handler returned successfully and acknowledgement was accepted;
- `DEAD_LETTERED`: retry attempts were exhausted.

The unique `(event_id, handler_name)` constraint prevents duplicate delivery rows.
Partial indexes support pending Outbox preparation, available deliveries, and
expired processing leases.

## Worker Lifecycle and Concurrency

Each polling cycle has two phases:

1. Claim pending Outbox rows, resolve their contracts, and create one delivery row
   per current registered handler. Unknown, unsupported, malformed, and unhandled
   contracts become preparation dead letters.
2. Claim eligible delivery rows, load the original event, reconstruct the typed
   dataclass, invoke only the handler named by that delivery, and acknowledge the
   result.

Workers claim bounded batches with a locked selection embedded in an atomic update:

```text
UPDATE ...
WHERE id IN (
    SELECT ...
    ORDER BY ...
    LIMIT ...
    FOR UPDATE SKIP LOCKED
)
RETURNING ...
```

`SKIP LOCKED` lets multiple workers divide available rows without waiting for one
another. Short claim transactions release row locks before handler execution.

`updated_at` acts as both the visibility timestamp and fencing token. A crashed
worker leaves a `PROCESSING` delivery behind; after the lease duration, another
worker may reclaim it. Completion, retry, and dead-letter updates include the
claimed timestamp and expected status. A stale worker therefore updates no row and
cannot overwrite a newer worker's outcome.

Concurrency is addressed in this order:

1. Design tables and relationships so independently changing state lives on
   independently contended rows. Per-handler delivery rows are the key example.
2. Use primary keys, foreign keys, check constraints, and uniqueness to prevent
   invalid states and duplicate facts.
3. Use conditional atomic statements, especially `UPDATE ... RETURNING`, to validate
   and change state in one database operation.
4. Use `DBLock` with explicit row locking only when correctness spans unavoidable
   multiple statements, such as serializing delivery creation against preparation
   dead-lettering.

Ordinary reads and fenced atomic updates do not receive `DBLock`. Repositories issue
explicit SQLAlchemy statements and never mutate loaded ORM state. Small result
shapes return explicit columns. When mapping requires more than four columns, the
repository selects or returns the mapped SQLAlchemy model as one typed row shape and
immediately converts it into the application record.

## Retry, Dead Letter, and Replay

Each claim increments the delivery attempt count. A failed handler is rescheduled
with bounded exponential backoff:

```text
min(base_delay * multiplier ** (attempt - 1), max_delay) + bounded jitter
```

The configured maximum delay remains an absolute cap after jitter. Retry settings
come from current worker configuration, so configuration changes affect deliveries
that have not reached a terminal state.

The latest failure traceback is retained while retrying. Once `max_attempts` is
reached, the delivery becomes `DEAD_LETTERED` and retains its error for diagnosis.
Successful completion clears earlier delivery errors.

Manual delivery replay changes matching dead-lettered rows to `RETRY`, clears their
terminal/error fields, resets `attempt_count` to zero, and grants a fresh bounded
retry cycle. Replaying repeatedly is an explicit operator action; automatic workers
never replay dead-lettered rows themselves. Preparation replay and delivery replay
are separate operations.

## Delivery Semantics and Handler Idempotency

Delivery is at least once. A handler may commit its own transaction and the worker
may crash before acknowledging the delivery. The same event-handler pair can then
run again after lease recovery.

The delivery ledger prevents concurrent ownership and tracks transport attempts,
but it cannot guarantee business idempotency inside another bounded context. Every
handler must use a durable consumer-owned guard and commit that guard with its state
change. A typical PostgreSQL handler uses the domain event UUID:

```python
@register_handler(UserJoinedStudyRoom)
async def update_projection(
    event: UserJoinedStudyRoom,
    context: EventHandlerContext,
) -> None:
    async with context.session_maker.begin() as session:
        receipt_id = await session.scalar(
            pg_insert(ConsumedEventReceipt)
            .values(
                consumer_name="ranking.update_room_projection",
                event_id=event.event_id,
            )
            .on_conflict_do_nothing()
            .returning(ConsumedEventReceipt.event_id)
        )
        if receipt_id is None:
            return

        await session.execute(projection_update_for(event))
```

The guard may instead be a consumer-owned natural uniqueness key when that better
represents the business operation. An in-memory set is never sufficient.

## Running and Configuring the Worker

Run the worker as a dedicated process:

```bash
python -u -m src.modules.events.entrypoint.worker
```

At startup it discovers every bounded context containing
`application/event_handlers.py` or an `application/event_handlers/__init__.py`,
imports those modules, validates decorator registrations, and then begins polling.
Do not maintain a handler-module list in environment configuration.

Existing settings are:

- `EVENTS__BATCH_SIZE`;
- `EVENTS__POLL_INTERVAL_SECONDS`;
- `EVENTS__LEASE_SECONDS`;
- `EVENTS__MAX_ATTEMPTS`;
- `EVENTS__BASE_DELAY_SECONDS`;
- `EVENTS__BACKOFF_MULTIPLIER`;
- `EVENTS__MAX_DELAY_SECONDS`;
- `EVENTS__JITTER_RATIO`;
- optional `EVENTS__WORKER_ID`.

Without a configured worker ID, the entrypoint derives one from hostname, process
ID, and UUIDv7. The worker logs loaded handler modules, completed batch counts,
polling failures, startup, and graceful shutdown as structured JSON.

## Operational Rules

- Keep claim transactions short; never execute a handler while holding claim locks.
- Preserve original Outbox payloads and terminal error details for diagnosis.
- Monitor preparation and delivery dead letters separately.
- Treat handler and event class names as persisted contracts during deployments.
- Apply schema and index changes through the project's Alembic deployment process.
- Redis is approved for bounded-context ephemeral state, but never for Outbox
  durability or delivery coordination. Do not add a broker, scheduler, or another
  infrastructure dependency unless PostgreSQL cannot satisfy a measured requirement
  and the project owner approves the addition first.
