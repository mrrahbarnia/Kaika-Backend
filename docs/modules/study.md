# Study Bounded Context

## Status

Approved domain specification for the Study bounded context. Implementations must preserve these rules unless the project owner explicitly changes them.

## Responsibility

Study owns study communities (rooms), their membership and moderation lifecycle, and study sessions.

A room is a community/container, not a learning subject. Its name, description, categories, visibility, or other metadata must never be used to infer what a member studied or why XP was granted.

## Ownership Boundary

Study owns:

- `StudyRoom`, including lifecycle, capacity, visibility, join policy, invitation code, and ownership.
- Room membership, join requests/waiting lists, member administration, and ownership transfer.
- `StudySession` and the rule that a user may have only one active session globally.

Study does not own:

- Users, authentication, or platform-admin identity (Identity).
- XP grants, XP balances, achievements, missions, or the reasons XP was granted (Gamification and other source modules).
- Room levels, progression requirements, and XP attribution. These concepts are intentionally deferred beyond MVP and require a fresh domain design when their product rules are known.
- Global rankings or leaderboards (Ranking).
- Category definitions or category hierarchy (Taxonomy).
- Notifications or messaging.

Study stores foreign identifiers from those contexts where necessary, but must not read or mutate their internal models or tables directly.

## Aggregates and Domain Objects

### `StudyRoom`

The aggregate root for room lifecycle and membership decisions. It owns:

- owner identifier;
- room metadata;
- zero or more taxonomy category identifiers;
- visibility and join policy;
- capacity, which may be unlimited;
- membership and pending join decisions;
- archive/soft-delete state;
- the MVP invitation code.

Room categories are discovery metadata only. Study references Taxonomy-owned category IDs; it does not own or duplicate the category tree.

### `RoomMembership`

Represents an accepted association between a user and a room. At minimum it records the room, user, role, and join/leave timestamps. Membership history is retained after the member leaves.

Join requests are pending admission records, not memberships. They may be represented inside the room aggregate or as an aggregate-owned entity, according to implementation constraints.

### `StudySession`

Represents one continuous study period associated with exactly one room and one user. MVP states are `ACTIVE` and `COMPLETED`. There is no pause/resume: ending and later studying creates two sessions.

## Room Discovery and Admission

Visibility and admission are independent concepts:

- Visibility: `VISIBLE` or `HIDDEN`.
- Join policy: `OPEN` or `APPROVAL_REQUIRED`.

This permits all four combinations:

| Visibility | Join policy | Discovery/admission behavior |
| --- | --- | --- |
| Visible | Open | Discoverable; eligible users join immediately. |
| Visible | Approval required | Discoverable; users request admission. |
| Hidden | Open | Not discoverable; an invitation code allows immediate admission. |
| Hidden | Approval required | Not discoverable; an invitation code creates a pending request. |

`PUBLIC` and `PRIVATE` are user-facing descriptions of join policy, not alternatives to `HIDDEN`.

For MVP, each room's invitation code is constant and does not expire or rotate automatically. Code lifecycle changes require a later explicit decision.

## Invariants

### Room lifecycle

- A room may have an optional closing time.
- Archiving is a normal business lifecycle action. An archived room accepts no new members and no new study sessions, while preserving history.
- Deletion is always soft deletion. Deleted rooms are hidden from ordinary users but remain visible to platform administrators.
- Platform administrators may soft-delete rooms.
- A room owner may not leave while other members remain unless ownership is transferred first.
- If the owner is the room's only member, leaving soft-deletes the room.
- User departure never erases membership history.

### Membership and capacity

- Only accepted, active members count toward room capacity.
- A `null` capacity means unlimited membership. A configured capacity must be a
  positive integer.
- Pending join requests do not consume capacity.
- A join request may be created while capacity remains; once accepted membership reaches capacity, new requests cannot be created.
- Capacity must be checked again atomically when a request is accepted, because concurrent acceptances may fill the room.
- An `OPEN` join must enforce a configured capacity atomically at admission.
- For MVP, owner and room admins may accept pending members. No finer-grained admin permission model exists yet.

### Study sessions

- A session belongs to exactly one user and one room.
- The user must be an active member of the room when starting a session.
- Archived or soft-deleted rooms cannot start sessions.
- A user may have at most one `ACTIVE` study session across all rooms, not one per room.
- Completion is terminal; completed sessions cannot be resumed.
- The global single-active-session rule should also be protected by a database constraint where supported.

### Semantic neutrality

- Room names, descriptions, and categories must not drive mission matching, subject classification, or XP eligibility.
- Category associations exist only for discovery and filtering.

## MVP XP Boundary

Study does not consume `XPGranted`, attribute XP to rooms, store contribution history, or evaluate room levels. It emits `StudySessionStarted` and `StudySessionCompleted` as public integration facts. Gamification may consume those facts and independently decide whether a session grants a user XP.

`StudySessionCompleted` includes both `started_at` and `completed_at`, allowing a
consumer to calculate elapsed study time without querying Study. The additive
`started_at` field is optional when decoding legacy schema-version-1 records;
consumers must safely ignore legacy completions that cannot supply a duration.

No dormant metric, adaptive-target, requirement, or AND/OR rule framework is part of MVP. Room leveling will receive a fresh design after its product rules and cross-context contracts are known.

## Domain Events

Events are past-tense facts emitted by Study aggregate roots. Suggested minimum event vocabulary:

### Room lifecycle and configuration

- `StudyRoomCreated`
- `StudyRoomArchived`
- `StudyRoomSoftDeleted`
- `RoomOwnershipTransferred`
- `RoomInvitationCodeCreated`

### Membership

- `StudyRoomJoinRequested`
- `UserJoinedStudyRoom`
- `StudyRoomJoinRequestRejected`
- `UserLeftStudyRoom`
- `RoomAdminAssigned`
- `RoomAdminRemoved`

### Sessions

- `StudySessionStarted`
- `StudySessionCompleted`

Event payloads must contain stable identifiers, occurred-at time, event ID, schema/version metadata where supported, and the facts consumers need without requiring access to Study's database. Event names describe completed domain facts, not commands.

## Incoming Integration Events

Study has no required incoming integration event for MVP. Future identity or taxonomy lifecycle requirements may introduce application-layer handlers after their behavior is explicitly defined.

Incoming handlers must be idempotent. External event contracts should be translated into Study-owned commands or values at the module boundary rather than leaking external domain models into Study.

## Cross-Module Communication

Cross-module communication is event-driven by default:

```text
Study domain action
    -> domain event collected by the aggregate
    -> application layer persists state and outbox message in one transaction
    -> outbox publisher sends the integration event
    -> interested modules consume it idempotently
```

Study domain code must not publish messages or know about the outbox, broker, HTTP, ORM, or other modules. The application layer collects aggregate events and persists them to the Outbox in the same transaction as domain state.

## Error Contract

Study follows Identity's reference error convention. Domain failures inherit
`DomainError`; use-case failures inherit `StudyApplicationError`, whose only shared
behavior comes from `MessageError`, never `DomainError`. Every concrete error defines
a stable, human-readable default message, while entrypoints own transport mapping.

Forbidden unless the project owner explicitly approves a specific exception:

- direct service calls from Study to Gamification, Ranking, Taxonomy, Identity, or another module;
- importing another module's domain or persistence models;
- querying or updating another module's tables;
- publishing to the message broker directly from domain code;
- having another module write Study-owned state.

Examples:

- Gamification may consume Study session facts and owns every decision and record related to granting XP.
- Ranking consumes Study events and owns leaderboard projections. Study does not update ranking tables.
- Taxonomy owns categories; Study stores category identifiers for discovery and must not make subject-based business decisions from them.

Study has one explicitly approved synchronous cross-module call: before creating a
room, its application service calls Taxonomy's public read-only `CategoryLookup`
contract with the requested UUIDs. Room creation fails when any identifier is unknown
or archived. The contract exposes no Taxonomy domain model, repository, ORM mapping,
or table. Validation is authoritative at lookup time; later category archival does
not rewrite existing Study associations.

## Transaction and Consistency Rules

- Aggregate state changes and their outbox records commit in one transaction.
- Consumers use event IDs or source transaction IDs for idempotency.
- Cross-module projections are eventually consistent.
- Capacity acceptance and global active-session enforcement require concurrency-safe database constraints/transactions in addition to domain checks.
- Domain logic remains testable without infrastructure.

## Definition of Done for Study Changes

- The behavior is owned by the correct Study aggregate.
- Every invariant affected by the change has domain tests.
- Relevant domain events use past-tense fact names.
- Application code collects events and writes them transactionally to the Outbox.
- Event consumers are idempotent.
- No direct cross-module calls, database access, or model imports were introduced.
- Database constraints protect concurrency-sensitive invariants.
- API handlers remain thin and contain no business rules.
- Any intentional change to this specification is documented and approved before implementation.
