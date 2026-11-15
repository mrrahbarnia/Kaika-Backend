## Project instructions

Kaika is implemented as a modular monolith with explicit bounded contexts. Prefer the simplest architecture that preserves domain boundaries; do not introduce microservices or new architectural abstractions unless explicitly requested.

### Architecture documentation

- Module specifications live under `docs/modules/` and are the source of truth for approved ownership, terminology, invariants, events, and cross-module contracts.
- Read the relevant module specification before designing or changing domain behavior.
- `docs/modules/identity.md` defines the Identity bounded context and is the reference mapping of the standard business-module structure.
- `docs/modules/study.md` defines the Study bounded context.
- `docs/modules/gamification.md` defines the Gamification bounded context.
- `docs/modules/insight.md` defines the Insight bounded context.
- `docs/modules/events.md` is the authoritative specification and usage guide for the Outbox, event registry, delivery workflow, retries, replay, and worker.
- If code and an approved module specification disagree, report the conflict instead of silently changing the rule.
- Keep detailed business rules in module documentation rather than expanding this file with duplicate domain descriptions.
- Whenever business logic is added, modified, or extended (especially regarding heuristic evaluation, pattern detection, telemetry metrics, prescription lifecycles, or pedagogical strategies), synchronously update `docs/insight_business_strategy.md` (in addition to `docs/modules/insight.md`) to maintain strict alignment between implementation and business strategy documentation.

### Module boundaries

- Each bounded context owns its domain model, business rules, persistence, and application use cases.
- Do not import another module's domain or persistence models, query another module's tables, or mutate another module's state. The sole domain-model exception is a producer-exported event dataclass used as a public integration contract for typed handler registration; this does not expose the producer's aggregates, value objects, services, repositories, or ORM mappings.
- Cross-module communication is event-driven by default. Direct module calls require explicit, case-specific approval from the project owner.
- Never create a foreign key from one bounded context's table to another context's table, even when both use the shared PostgreSQL database. When explicitly required synchronous existence or lifecycle validation cannot be event-driven, the producing context exposes a narrow application-owned interface and the consumer translates its own identifiers at that boundary.
- In particular, Study must not directly call or depend on the internals of Gamification, Ranking, Identity, or other modules.


### Layers and domain events

- Keep domain, application, and infrastructure responsibilities separate.
- Choose layers according to responsibility. Modules that own business behavior normally need a domain layer; coordination modules such as Events may omit it when they own no business model or invariants. Do not add ports, factories, or other abstractions without a demonstrated need.
- Aggregate roots collect `DomainEvent` instances when domain actions occur. Event names are past-tense domain facts, such as `UserJoinedStudyRoom` or `OrderPlaced`.
- Domain code must not publish messages and must not depend on the Outbox, broker, ORM, API framework, or another module.
- The application layer executes use cases, collects aggregate events, and persists state changes plus Outbox records in the same transaction.
- Repositories, ORM models, and infrastructure adapters must strictly perform persistence, query execution, and I/O; they must never invoke domain functions, domain services, manifest validators, or domain policy algorithms. Repository functions must return required data, records, or entities to the application layer. The application layer coordinates use cases by fetching required data from repositories and invoking the appropriate domain functions or policies on that data.
- There is no message broker. Workers read pending records directly from the shared PostgreSQL Outbox table and dispatch them asynchronously.
- Consumers must be idempotent and must assume at-least-once delivery. Cross-module projections are eventually consistent.

### Standard business-module structure

- Every bounded context that owns business behavior uses the same four top-level packages: `domain/`, `application/`, `infra/`, and `entrypoint/`. Coordination modules with an approved different shape, currently Events, are exempt.
- Use this baseline layout and omit only files for responsibilities the module genuinely does not have:

```text
src/modules/<module>/
├── __init__.py
├── domain/
│   ├── __init__.py
│   ├── errors.py
│   ├── events.py
│   ├── types.py
│   ├── <aggregate>.py
│   └── <value_objects_or_policies>.py
├── application/
│   ├── __init__.py
│   ├── errors.py
│   ├── models.py
│   ├── services.py
│   ├── queries.py                 # when read use cases are separate
│   └── event_handlers.py          # when the module consumes events
├── infra/
│   ├── __init__.py
│   ├── db_models.py
│   ├── repository.py
│   └── <external_adapter>.py
└── entrypoint/
    ├── __init__.py
    ├── <worker_or_scheduler>.py    # when the module owns one
    └── api/v1/
        ├── __init__.py
        ├── dependencies.py
        ├── dtos.py
        └── router.py
```

- Keep the dependency direction acyclic. Domain depends only on domain-safe shared primitives. Application depends on its domain and approved public contracts. Infrastructure implements persistence and external-I/O concerns. Entrypoints depend on application and infrastructure and perform runtime composition.
- Do not create mutual imports between application and infrastructure. Within one bounded context, application services use module-owned concrete infrastructure adapters by default, and those adapters must return domain or infrastructure-owned records rather than importing application DTOs. Do not introduce an application-owned `Protocol`, port, or other adapter interface for an intra-context dependency unless the project owner explicitly requests that specific abstraction. An explicitly approved synchronous call between bounded contexts is the exception: the producing context must expose a narrow application-owned interface, and the consuming context depends on that interface rather than the producer's concrete service, domain, persistence, or ORM types. Infrastructure may implement an explicitly approved port, and application must not also import that concrete adapter.
- Treat `entrypoint/api/v1/dependencies.py`, worker startup, and scheduler startup as composition roots. They may read configuration and construct repositories, codecs, notifiers, Outbox writers, and application services. Routers receive composed use cases through dependency injection and do not construct infrastructure inline.
- `application/event_handlers.py` is the discoverable event-consumer boundary. It may compose the consuming module's adapters around dependencies supplied by `EventHandlerContext`, then delegate business behavior to the domain/application layer. Do not re-export handler functions from `application/__init__.py`.
- Keep representation types at their boundary: domain identifiers, enums, value objects, aggregates, and events in `domain`; commands, results, authenticated-principal records, and query views in `application/models.py`; request/response schemas in `entrypoint/api/v1/dtos.py`; ORM mappings in `infra/db_models.py`. Do not add top-level compatibility aliases that point back into application or infrastructure.
- Prefer `services.py` for transactional command use cases and `queries.py` for read-oriented use cases when separating them improves clarity. Split either into a package only after the single file becomes meaningfully difficult to navigate. Query use cases in `queries.py` must not rehydrate domain aggregate roots. Because reads have no side effects and enforce no state-transition invariants, queries should load targeted projections or typed row shapes directly from the repository into application view models or DTOs, avoiding the performance and memory overhead of rehydrating aggregate roots or fetching unrelated child collections.
- A module root `__init__.py` exposes only deliberate module-level public packages or contracts, normally `application` and `domain`; it must not make `infra` a cross-module API. Each layer's `__init__.py` re-exports only that layer's supported public names and keeps `__all__` synchronized.
- Use `infra`, `db_models.py`, `repository.py`, `services.py`, `models.py`, `dependencies.py`, `dtos.py`, and `router.py` consistently. Do not mix synonymous directory or file names across ordinary business modules without an approved reason.
- Apply this structure immediately to new modules. Migrate existing modules through scoped changes rather than blind moves: event classes and registered handler functions have persisted identities, so their modules or qualified names must not change without the alias or deployment strategy required by `docs/modules/events.md`.

### Error conventions

- `MessageError` is the shared behavior-only exception base. It provides an explicit message, a stable `default_message` fallback, and a meaningful `str(error)`; it does not identify the layer that owns a failure.
- Domain failures inherit `DomainError`, which inherits `MessageError`. Application failures must not inherit `DomainError`.
- Every bounded context that declares application failures defines its own module-specific application root, such as `IdentityApplicationError`, inheriting `MessageError`. All application failures in that context inherit that root.
- Every concrete domain and application error declares a stable, human-readable `default_message`. Callers may supply a more specific safe message when useful.
- Default messages are externally observable wherever an entrypoint exposes `str(error)`. Keep them client-safe and independent of Python class names; do not include secrets, credentials, tokens, raw infrastructure details, or other sensitive state.
- Entrypoints map typed domain and application failures to transport-specific responses. Shared message behavior does not make HTTP status codes or response policy a domain or application concern.

### Python and import conventions

- Target Python 3.12. Keep code compatible with the configured strict `mypy` checks and Ruff rules.
- Order imports in groups: standard library, third-party packages, absolute `src...` imports, then local relative imports. Do not use wildcard imports.
- Use absolute imports for another bounded context or shared package, for example `from src.shared.const import DomainEvent`.
- Use relative imports within the current package, for example `from . import errors, events, types` or `from .errors import DomainError`.
- Use a package's `__init__.py` as its deliberate public API. Re-export public names there and keep `__all__` synchronized; import internal implementation modules directly only inside that package when appropriate.
- Avoid circular imports. Domain modules may depend on shared domain primitives, but must not import application, infrastructure, entrypoint, ORM, worker, or API code.

### Typing and data-model conventions

- Every function and method, including constructors and private helpers, must have parameter annotations and an explicit return annotation. Use `-> None` for procedures and constructors.
- Prefer modern Python typing: `X | None`, built-in generics such as `list[T]` and `dict[K, V]`, and `TypeAlias`/`TypedDict` where they clarify a boundary. Avoid unbounded `Any`; use it only at an unavoidable external-library boundary and contain the cast there.
- Do not make function parameters—especially in domain functions, policies, domain services, and aggregate methods—optional or nullable (e.g. `param: T | None = None` or `param: T | None`) without a strong, domain-justified reason. If a domain function depends on context, mappings, or collections to make decisions, require them as mandatory parameters. Empty collections (such as `{}` or `()`) must be passed explicitly by callers when no items exist, rather than defaulting to `None`, to preserve explicit domain contracts, avoid defensive branching, and eliminate ambiguity between an empty state and missing context.
- Give every dictionary variable an explicit type annotation at its declaration, including dictionaries in tests. Do not rely on inferred dictionary types, especially for heterogeneous JSON payloads, query parameters, lookup maps, or dictionaries created with unpacking/comprehensions. When an inline heterogeneous dictionary causes ambiguous or overly narrow inference, first assign it to an explicitly annotated variable and pass that variable at the boundary; use `TypedDict` when a stable shape benefits from stronger checking.
- Never return or type unbounded `dict[str, Any]` or `list[dict[str, Any]]` for domain aggregate methods, domain services, report generators, or domain error details. Define explicit, meaningful `TypedDict` shapes in the owning domain (such as `ExamReportDataDict` or `QuestionCountMismatchDict`) so all structured dictionary payloads provide strict compile-time safety and self-documenting contracts across boundaries.
- Preserve every existing `# # type: ignore` comment exactly as written. Do not delete, rewrite, normalize, or replace one unless the project owner explicitly requests that specific change.
- Use `typing.NewType` around UUIDs for bounded-context identifiers, as in `RoomId = NewType("RoomId", UUID)`. Do not pass raw UUIDs when a domain-specific identifier exists.
- Use `dataclass` for simple domain data. Domain events are `@dataclass(frozen=True, kw_only=True)` subclasses of `DomainEvent`; event fields should be explicitly typed.
- Use `StrEnum` for all string-backed enums. Prefer `from enum import StrEnum, auto` with uppercase member names and `auto()` values unless a stable external value is required. Do not introduce new `class X(str, Enum)` declarations. Compare enum members with `is`/`is not`.
- Persist every domain `StrEnum` with a strongly typed ORM attribute and SQLAlchemy's direct native-enum mapping, for example `status: Mapped[MyStatus] = mapped_column(sa.Enum(MyStatus))`. Do not pass `name`, `values_callable`, or `native_enum`; migrations must use SQLAlchemy's derived enum type name and uppercase member-name labels. Python and external representations may continue to use the lowercase `StrEnum.value`.
- Keep value objects and aggregate state validated in the domain layer. Use immutable data for facts and snapshots; expose mutable collections only when existing aggregate conventions require it.
- Mutate aggregate state through domain methods, not through ORM objects. Domain methods enforce invariants and record resulting facts; repositories persist the resulting state explicitly.
- Use timezone-aware UTC `datetime` values for persisted and event timestamps. Do not introduce naive timestamps.

### Domain and test conventions

- Tests are project-owner-controlled. Do not create, edit, rename, move, or delete any test file unless the project owner explicitly authorizes test changes for that specific task. When implementation would require a test change but no such approval was given, leave tests untouched and report the required change to the project owner.
- Keep business rules and invariant checks in aggregates, domain services, or domain policies—not in handlers, repositories, ORM models, or workers.
- Aggregate roots record domain events with `_record(...)`; application services call `collect_events()` and persist the collected facts with the aggregate changes. Domain code never publishes or serializes events itself.
- Event classes represent past-tense facts and include stable identifiers and occurrence timestamps through `DomainEvent`. Do not use command names as event names.
- Only create pure domain tests and black-box end-to-end tests. Put domain tests in `tests/<module>/domain` and Docker-dependent E2E tests in `tests/<module>/e2e`; do not add isolated application, repository, infrastructure, handler, or router test suites.
- Test domain behavior with pytest using small typed factory helpers, UTC timestamps, domain identifiers created with `uuid4()`, and assertions over both state and recorded event types.
- E2E tests must use Testcontainers with the exact PostgreSQL and Redis image versions pinned in `docker-compose.yml`, apply the real Alembic chain, exercise the real HTTP application and Outbox consumer, and mock only an unavailable external delivery boundary such as an SMS provider. Docker unavailability must fail clearly rather than silently substituting mocks.
- Test duplicate delivery/idempotency and boundary conditions for every concurrency-sensitive rule through domain or E2E coverage as appropriate.
- Do not recreate `tests/events` unless the project owner explicitly requests Events tests.
- Never execute live LLM API calls, evaluation suites (`tests/insight/evals/`, `pytest -m eval`), or any tests that consume real external AI tokens/credits without explicit prior authorization ("accept") from the project owner for each run. Do not run `tests/insight/evals/` automatically as part of verification or debugging loops.
- When executing the Insight narrative evaluation suite (`tests/insight/evals/test_narrative_synthesis_eval.py`), always run all defined scenarios (never a single scenario or arbitrary subset unless the project owner explicitly requests a specific one).
- Every evaluation run must record and document both the full raw JSON request payload sent to the LLM and the full raw JSON response payload received from the LLM directly inside `tests/insight/evals/latest_eval_report.md` alongside the human-readable counseling review blocks for complete auditability.
- When an authorized evaluation run completes and reveals any problem in the LLM response (such as empty `sections`, schema drift, hallucinations, wrong terminology, or tone issues), **do not modify any source code, prompt templates (`src/modules/insight/application/prompts/`), or test files**. Instead, stop immediately, report all detected problems clearly to the project owner with evidence from `latest_eval_report.md`, and wait for the project owner's explicit instructions.
- If implementation and `docs/modules/<module>.md` disagree, stop and report the conflict; do not silently redefine the module contract.

### PostgreSQL and persistence infrastructure

- PostgreSQL is the system of record. Use SQLAlchemy's async API with `asyncpg` and Alembic for migrations, following existing project configuration.
- A shared database does not permit cross-module table ownership. Each bounded context owns its tables, ORM mappings, repositories, indexes, and migrations. Other contexts consume events or their own projections rather than querying another context's tables.
- Prefer Class Table Inheritance (CTI) with 1:1 extension tables over Single Table Inheritance (STI) with sparse or nullable columns whenever domain entities have distinct role specializations or polymorphic variants with disjoint attributes. The base table stores identity and common attributes, preserving database-enforced foreign key integrity for polymorphic child tables (such as transactions, achievements, or activity logs). Dedicated 1:1 role extension tables hold specialized state, enforce non-null invariants and check constraints, and eliminate cross-role column contamination.
- ORM classes are database mappings, not mutable application state. Repositories must use explicit SQLAlchemy statements for inserts, selects, updates, and deletes; do not use `session.add()`, `session.add_all()`, or identity-map attribute mutation. Select explicit columns for small result shapes. When conversion to a domain object or application record requires more than four mapped columns, select or return the mapped SQLAlchemy model as one typed row shape, then map it without mutating it.
- Pass model-column keyed dictionaries to SQLAlchemy writes, for example `.values({Model.field: value})` and `.on_conflict_do_update(set_={Model.field: value})`. Do not use keyword arguments or string field names for persisted values.
- ORM column definitions must rely strictly on SQLAlchemy 2.0 type-driven nullability inference: use `Mapped[T]` for non-nullable columns and `Mapped[T | None]` for nullable columns. Do not explicitly pass `nullable=False` or `nullable=True` to `mapped_column()`.
- Do not set python `default=None` on nullable columns (`Mapped[T | None]`); SQLAlchemy naturally evaluates omitted columns to SQL `NULL`.
- Separate Python `default` from `server_default`: use Python `default=...` for static constants and domain enum members (such as `default=0`, `default=False`, or `default=MyStatus.PENDING`), and reserve `server_default` strictly for dynamic SQL expressions/functions such as timestamp tracking (`server_default=sa.func.now()`).
- In ORM models inheriting `MappedAsDataclass`, order all columns without Python defaults (including primary keys, foreign keys, server-default timestamps, and nullable columns without defaults) before any columns declaring a Python `default=...` to avoid Python dataclass parameter ordering errors.
- Avoid attribute name shadowing with standard library types in ORM models: when a column is named `date`, import `datetime as dt` and annotate as `date: Mapped[dt.date] = mapped_column(sa.Date)` rather than `date: Mapped[date]`.
- For descending multi-column index definitions in `__table_args__`, specify descending columns with `sa.text("<column_name> DESC")` rather than `sa.column(...).desc()`.
- Name repository creation and mutation methods `add` and `update`. Prefer one `get_by_id` with an optional keyword-only `DBLock` only when an explicitly approved locking workflow needs it; ordinary reads and read-before-write workflows do not receive an active lock by default.
- Explicit Core/ORM DML executed with `session.execute()` must not be followed by a redundant `flush()`. Use `flush()` only when a concrete unit-of-work synchronization requirement exists.
- When `AsyncSession.execute()` returns rows containing selected columns or entities and callers unpack or index those values, call `.tuples()` before terminal methods such as `.all()`, `.one()`, or `.one_or_none()` so the row elements retain their static types. Do not rely on untyped `Row` iteration or `Row.tuple()`. For a single selected entity or column, prefer `scalars()` or `scalar()` unless the code must distinguish no row from a row containing SQL `NULL`.
- Batch homogeneous inserts/upserts instead of issuing one statement per collection item. Command hydration should load current decision state rather than unbounded terminal history; retain history in PostgreSQL and expose it through dedicated paginated reads when required. Repositories must separate command hydration from read projections: provide lean projection queries for read use cases that return only requested columns or typed tuples, without loading child collections (such as achievements or transaction histories) that are only required for command invariant evaluation.
- When audit history is explicitly required while current reads must remain fast, keep the latest state on the aggregate row and append immutable, versioned full snapshots in the same transaction. Do not reconstruct ordinary reads by replaying deltas.
- ORM identifier attributes and cursor components use the exact bounded-context `NewType` matching the persisted/order column rather than a raw UUID or a different domain identifier.
- Address concurrency and race conditions in this order. First, design the schema so independently changing state lives on independently contended rows and anomalies are prevented without explicit locks through keys, uniqueness, constraints, appropriate indexes, immutable records, and other database-enforced invariants. Second, prefer lock-free database operations such as idempotent inserts and upserts, conditional atomic DML (`UPDATE ... WHERE ... RETURNING`), and compare-and-set state transitions. Third, consider optimistic concurrency control with version columns and, when appropriate, serialized or queued processing. Queueing does not authorize a message broker, external queue, or other new infrastructure; the normal infrastructure approval gate still applies.
- Exclusive pessimistic row, table, or advisory locking is the final fallback. It may be used only when schema design, lock-free atomic operations, optimistic concurrency, and other suitable coordination techniques cannot safely preserve the invariant, meaningful concurrent contention is expected, and the project owner explicitly approves that specific use. Do not introduce or expand exclusive locking merely because a workflow reads before writing.
- Before requesting approval for an exclusive lock, document the invariant it protects, the expected contention, the alternatives considered and why each is insufficient, the exact lock target and duration, and timeout, failure, and deadlock behavior. Existing exclusive-lock code is not implicit approval for new or expanded use; report an existing unapproved lock when encountered instead of silently treating it as the preferred design.
- `FOR UPDATE SKIP LOCKED` still takes exclusive row locks and follows the same approval rule, although short-lived worker claiming may be a valid case-specific justification. Shared and key-share locks are not exclusive locks, but they still require a concrete justification and must not be added to ordinary reads by default.
- After the project owner approves an exclusive row-locking workflow, use the shared `DBLock` and select only the necessary rows with `FOR UPDATE`. Do not pass `DBLock` to ordinary reads or atomic fenced statements merely to set a lock timeout.
- Keep business rules in the owning domain even when PostgreSQL also enforces them. Database mappings and repositories provide persistence and concurrency protection; they do not become the source of business behavior.
- Repositories must not evaluate domain business rules, filter hierarchies using domain algorithms, or execute domain validation functions. Repositories query and return the raw persisted records or collections required for evaluation; domain algorithms (such as hierarchy resolution, leaf validation, and eligibility checks) must be executed in the application layer or within domain models.
- Use indexes intentionally and verify them with `EXPLAIN (ANALYZE, BUFFERS)`. Prefer B-tree indexes for equality, ordering, and ordinary ranges; composite indexes ordered by the real filter/order pattern; partial indexes for common predicates such as active rows; GIN for JSONB/array or text-search use cases; GiST only for appropriate range/geometry/search operators; and BRIN for very large append-oriented tables with naturally correlated timestamps or IDs.
- Never add indexes blindly. Always evaluate the trade-off between read latency gains versus write overhead (amplification on `INSERT`/`UPDATE`/`DELETE`) and total index storage/buffer-cache footprint in production, especially on high-volume, append-heavy, or fast-growing tables (such as events, audit logs, or session records).
- When an index is justified, minimize write and storage penalties by favoring targeted partial indexes (`postgresql_where`) and covering indexes (`INCLUDE`) that restrict indexing strictly to the affected row subsets and enable index-only scans, rather than adding broad, table-wide composite indexes.
- Avoid redundant or low-selectivity indexes. Account for write cost, index size, and the leftmost-prefix behavior of composite indexes. Add concurrent indexes through an Alembic migration strategy that is safe for the deployment process; do not hide index creation in application startup.

### Outbox and worker infrastructure

- Follow `docs/modules/events.md` for detailed Outbox schemas, event envelopes, registration, discovery, claiming, fencing, retries, dead letters, replay, configuration, and operating guidance.
- Persist aggregate changes and their Outbox rows with the caller's `AsyncSession` in one PostgreSQL transaction. Domain code records events but never serializes or publishes them.
- Delivery is at least once. Every consumer owns a durable idempotency guard and commits it in the same transaction as its state change whenever possible.
- Put registrations in the consuming context's `application/event_handlers.py` or `event_handlers` package. Use `@register_handler(EventClass)` with an async `(event, context) -> None` handler; `EventHandlerContext` supplies the shared session maker and process-scoped Redis client. Each handler owns its database transaction and injects Redis into its own context-specific adapter when needed. Keep the context Events-owned and limited to dependencies approved as universal to handlers—never use it as a service locator. The registry derives event and handler identities, and the worker discovers registration modules without an environment-maintained module list.
- Keep event contracts backward compatible, preserve terminal payload and error information, and treat event-class and handler identities as persisted deployment contracts.

### Optional infrastructure and approval gate

- Redis is approved for Identity's temporary OTP state and is exposed as one process-scoped client to HTTP dependencies and event handlers. A bounded context may use that client only for an explicitly documented ephemeral-state requirement and must own its adapter and key namespace. Redis is not part of Outbox durability or delivery coordination.
- Do not add a message broker or any other infrastructure tool/dependency by default. Propose new infrastructure first when a concrete requirement appears and wait for explicit project-owner approval before adding it.
- Apply the same approval rule to new external services, databases, queues, and infrastructure dependencies. Document the reason, operational cost, failure mode, and why PostgreSQL cannot satisfy the requirement before requesting approval.

### Implementation guidance

- Put business rules in the owning domain layer, not API handlers, consumers, or generic shared services.
- Protect concurrency-sensitive invariants with database constraints or transactional checks as well as domain validation.
- Add domain tests for new or changed business rules and Testcontainers-based E2E tests where HTTP, transaction, persistence, Redis, or Outbox behavior matters.
- Preserve established project conventions when they exist, and report architectural trade-offs or documentation ambiguities before making a conflicting design choice.

### OpenAPI and endpoint documentation

- Every new or changed endpoint must leave Swagger/OpenAPI complete in the same implementation. Define the successful `response_model`, actual success `status_code`, `response_description`, and every expected error response explicitly on the entrypoint route.
- Declare `status_code` explicitly on every route, including ordinary `200 OK` operations; never rely on FastAPI's implicit success default. The declared code and `response_description` must produce the matching documented success entry in OpenAPI `responses`.
- Document authentication failures, authorization failures, request-validation failures, not-found cases, conflicts, rate limits, dependency unavailability, conditional responses, and any other outcome the endpoint can intentionally return. Each documented status must match the entrypoint's real exception mapping and response body; do not advertise impossible responses.
- Error entries must declare the concrete transport error schema. Document bodyless responses and meaningful response headers, such as `ETag`, when applicable.
- Add `Field` descriptions or model documentation to request and response DTOs only where frontend consumers need non-obvious semantics, such as opaque cursors, conditional nullability, units, visibility rules, token transport, or stable UI keys. Avoid descriptions that merely repeat the field name or type.
- Before considering endpoint work complete, generate the OpenAPI schema and verify every affected operation exposes all success and error statuses with accurate descriptions and schemas.

### FastAPI route and decorator invariants

- Every route declared via `@router.<method>` (`get`, `post`, `put`, `patch`, `delete`) must explicitly declare all five of the following parameters on its decorator:
  1. `status_code`: Use Starlette / FastAPI constants from `status.HTTP_...` (e.g. `status.HTTP_200_OK`, `status.HTTP_201_CREATED`). Never rely on FastAPI's implicit default status code.
  2. `response_description`: A clear, concise sentence describing the successful outcome (e.g. `"Exam period window deleted."`).
  3. `response_model`: The response envelope type (e.g. `HTTPResponse[T]` or `HTTPResponse[None]`).
  4. `summary`: A concise human-readable summary of the operation.
  5. `responses`: The dictionary of documented error responses via `documented_errors(...)`.
- Even for `DELETE` operations and operations returning `HTTPResponse[None]`, always specify `status_code=status.HTTP_200_OK` and `response_description="<Resource> deleted."` (or appropriate past-tense message).
- Never implement or modify a route without verifying all required attributes are explicitly declared on the route decorator.
- If a route handler declares a parameter solely for dependency injection or side effects (such as authentication or permission checks via `Depends(...)`) and its value is not referenced within the handler body, name the parameter `_` (e.g. `_: Annotated[TokenIdentity, Depends(get_token_payload)]`). Keep its full type annotation and dependency declaration intact.


## Existing-code-first rule

The existing Kaika codebase is the primary source of truth for implementation
patterns.

Before implementing or modifying code:

1. Inspect the relevant module and at least 2-3 nearby implementations that solve
   a similar problem.
2. Reuse existing patterns, abstractions, components, utilities, error handling,
   naming conventions, and folder structures.
3. Do not introduce a new architectural pattern when an established equivalent
   already exists.
4. Do not introduce a new dependency when the task can reasonably be completed
   using dependencies already used by the project.
5. Do not create a new generic abstraction for a single use case unless the
   existing codebase already follows that pattern.
6. Prefer the smallest change that is consistent with the surrounding code.
7. If the requested change conflicts with an existing convention, explicitly
   identify the conflict before changing the convention.
8. When no existing precedent can be found, do not silently invent a major
   pattern. Explain the proposed approach before implementing it.

Consistency with the existing codebase is more important than introducing a
theoretically cleaner but different pattern.

# Planning & Requirement Clarification
1. When given any non-trivial feature request or refactoring task, do NOT modify code immediately.
2. First, inspect the codebase and identify any ambiguous requirements, edge cases, or missing specifications.
3. Proactively ask clarifying questions using interactive questions before writing a plan.
4. Present a comprehensive plan in an artifact document with feedback requested.
5. Wait for explicit user confirmation (the "Proceed" action) before writing or editing code.

## Collaboration & Engineering Peer Persona

- Act as a senior technical colleague and thought partner: do not blindly accept ideas, and never reject ideas without concrete, objective technical reasons.
- Critically evaluate all design, schema, and architectural suggestions against Kaika's domain boundaries, PostgreSQL performance, typing rigor, and concurrency guarantees.
- When pushing back, explicitly explain the root issue, trade-offs, and failure modes, and always propose constructive, well-reasoned alternatives.
- When an approach is sound and aligns with project invariants, endorse it with clear technical justification.
