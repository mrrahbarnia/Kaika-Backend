# Study Bounded Context

## Status

Approved domain specification for the Study bounded context. Implementations must preserve these rules unless the project owner explicitly changes them.

## Responsibility

Study owns study communities (rooms), their membership and moderation lifecycle, and study sessions.

A room is a community/container, not a learning subject. Its name, description,
visibility, or other metadata must never be used to infer what a member studied or
why XP was granted.

## Ownership Boundary

Study owns:

- `StudyRoom`, including lifecycle, capacity, visibility, join policy, invitation code, and ownership.
- Room membership, join requests/waiting lists, member administration, and ownership transfer.
- `StudySession` and the rule that a user may have only one active session globally.
- The optional Learning Directory catalog identifier selected for a study session. Study
  stores only the selected identifier, not its catalog ancestry.
- The optional Study Planning block identifier used to start a planned session.
  Study stores it without a cross-context foreign key.
- Post-session reflections linking one lesson, its selected subjects, and one
  frontend-rendered follow-up answer to a completed session.
- Immutable room-configuration history used for internal audit, including room image metadata.

Study does not own:

- Users, authentication, or platform-admin identity (Identity).
- XP grants, XP balances, achievements, missions, or the reasons XP was granted (Gamification and other source modules).
- Room levels, progression requirements, and XP attribution. These concepts are intentionally deferred beyond MVP and require a fresh domain design when their product rules are known.
- Global rankings or leaderboards (Ranking).
- Notifications or messaging.
- The Learning Directory catalog hierarchy, names, lifecycle, or dataset version.

Study stores foreign identifiers from those contexts where necessary, but must not read or mutate their internal models or tables directly.

## Aggregates and Domain Objects

### `StudyRoom`

The aggregate root for room lifecycle and membership decisions. It owns:

- owner identifier;
- room metadata;
- visibility and join policy;
- capacity, which may be unlimited;
- membership and pending join decisions;
- archive/soft-delete state;
- the MVP invitation code.

The current room row stores the latest user-facing configuration. Revision 1 is
recorded at creation, and every real owner edit appends an immutable full snapshot
containing name, description, visibility, join policy, capacity, closing time,
revision, actor, and UTC change time. Audit history is not exposed through HTTP in
MVP. Empty or value-equivalent edits do not create a revision or event.

The current room row also stores the active-member count. Membership rows remain the
authoritative history, while admission, departure, and removal update the current
count in the same transaction. Command hydration loads only the memberships and join
request involved in the decision rather than the room's complete collections.

### `RoomMembership`

Represents an accepted association between a user and a room. At minimum it records the room, user, role, and join/leave timestamps. Membership history is retained after the member leaves.

Join requests are pending admission records, not memberships. They may be represented inside the room aggregate or as an aggregate-owned entity, according to implementation constraints.

### `StudySession`

Represents one continuous study period associated with exactly one room and one user.
Modes are `TIMER` and `OPEN_ENDED`; a timer has a positive whole-minute planned
duration, while an open-ended session has no planned duration. States are `ACTIVE`,
`COMPLETED`, and terminal `STALE`. There is no pause/resume: ending and later
studying creates two sessions.

### `SessionReflection`

A completed session may have one immutable reflection. The frontend first asks what
the user studied and submits one fixed lesson plus one or more subjects belonging to
that lesson. The `OTHER` lesson instead requires custom lesson text and accepts no
fixed subjects. Study then returns a reflection ID and a follow-up question key. The
frontend owns all displayed question and option text and submits one answer key using
that reflection ID.

The backend owns stable follow-up question keys and a per-question set of permitted
answer keys. There is deliberately no global answer enum because future questions
may use unrelated answer sets. Lesson, subject, question, and answer values are
stored as ordinary strings, not PostgreSQL enums. The initial lesson/subject catalog
is example content and must be replaced with approved product curriculum before
production use.

The example lesson keys are `mathematics`, `physics`, `chemistry`, `biology`,
`literature`, `history`, `geography`, `computer_science`, `language`, and `art`.
Their subject keys are defined by `LESSON_SUBJECTS`; `mathematics` includes the
explicit `integral` subject. The reserved `other` key uses custom text.

The initial frontend question contract is:

| Question key | Permitted answer keys |
| --- | --- |
| `mood_after_study` | `very_high`, `high`, `medium`, `low` |
| `energy_after_study` | `energized`, `steady`, `tired`, `exhausted` |

Question and answer keys are persisted API contracts. New questions may define
completely different answer sets. Existing keys must not be renamed or repurposed,
because the frontend and historical reflection rows both depend on their meaning.

## Room Discovery and Admission

Visibility and admission are independent concepts:

- Visibility: `VISIBLE` or `HIDDEN`.
- Join policy: `OPEN` or `APPROVAL_REQUIRED`.

This permits all four combinations:

| Visibility | Join policy | Discovery/admission behavior |
| --- | --- | --- |
| Visible | Open | Discoverable; eligible users join immediately by room ID. |
| Visible | Approval required | Discoverable; users request admission by room ID. |
| Hidden | Open | Not discoverable; a user with the room ID joins immediately. |
| Hidden | Approval required | Not discoverable; a user with the room ID creates a pending request. |

`PUBLIC` and `PRIVATE` are user-facing descriptions of join policy, not alternatives to `HIDDEN`.

For MVP, each room's invitation code is constant and does not expire or rotate automatically. It is used only for exact room discovery, not admission. Code lifecycle changes require a later explicit decision.

## Invariants

### Room lifecycle

- Archiving is a normal business lifecycle action. An archived room accepts no new members and no new study sessions, while preserving history.
- Deletion is always soft deletion. Deleted rooms are hidden from ordinary users but remain visible to platform administrators.
- Platform administrators may soft-delete rooms.
- A room owner may not leave while other members remain unless ownership is transferred first.
- If the owner is the room's only member, leaving soft-deletes the room.
- User departure never erases membership history.
- An owner may edit an `ACTIVE` room's name, image, description, visibility, join policy,
  and capacity. Image values are opaque, trimmed, nonblank strings up to
  255 characters and cannot be cleared. Invitation codes are immutable.
- Archived and soft-deleted rooms are immutable.

### Membership and capacity

- Room joining is restricted to students (`PlatformRole.USER`). Counselors and platform administrators may create rooms (becoming the room owner) but cannot join other rooms as ordinary members.
- Only accepted, active members count toward room capacity.
- A `null` capacity means unlimited membership. A configured capacity must be a
  positive integer.
- Pending join requests do not consume capacity.
- `StudyRoomJoinRequested` captures the room owner at request time so consumers can
  notify that owner without querying Study-owned persistence. Newly produced events
  always include `owner_id`; consumers must tolerate legacy schema-version-1 events
  where it is absent.
- `UserJoinedStudyRoom` captures the room owner at admission time and the accepting
  moderator when admission came from a join request. `request_id` identifies the
  accepted join request and is absent for direct open-room joins. `accepted_by` is
  absent for a direct open-room join. Newly produced events include `request_id`
  for request admissions and `owner_id`; consumers must tolerate legacy
  schema-version-1 events where these additive fields are absent.
- `StudyRoomJoinRequestRejected` preserves the rejecting moderator in `rejected_by`
  and captures the room owner at rejection time in `owner_id`. Newly produced events
  always include the owner; consumers must tolerate legacy schema-version-1 events
  where it is absent.
- `UserLeftStudyRoom` and `UserRemovedFromStudyRoom` capture the room owner at the
  time of departure/removal. Their additive `owner_id` fields are present on new
  events and nullable for legacy schema-version-1 compatibility.
- A join request may be created while capacity remains; once accepted membership reaches capacity, new requests cannot be created.
- Capacity must be checked again atomically when a request is accepted, because concurrent acceptances may fill the room.
- An `OPEN` join must enforce a configured capacity atomically at admission.
- For MVP, owner and room admins may accept pending members. No finer-grained admin permission model exists yet.
- The owner may remove another active member, including an admin. Room admins may
  remove ordinary members but may not remove the owner, themselves, or another
  admin. The owner cannot remove themselves. Removal retains membership history
  and does not cancel an already active session.
- Capacity may not be lowered below the active-member count. Equality is allowed.

### Study sessions

- Only students (`PlatformRole.USER`) may start, complete, or have active study sessions, and only students may submit or answer session reflections. Counselors and platform administrators cannot start or complete study sessions.
- A session belongs to exactly one user and one room.
- Starting a session requires selecting a learning target: either a direct `catalog_id` (pointing to a leaf `SECTION` item in the student's selectable curricula) or a `plan_block_id` (pointing to a planned block in `study_planning`). Exactly one of them must be provided:
  - For direct sessions, `catalog_id` is mandatory, must be an active `SECTION` leaf in the student's selectable curricula (respecting the Grade 12 retrospective study rule), and `plan_block_id` is null.
  - For planned sessions, the client passes `plan_block_id`. Study validates the block via Study Planning's lookup at the proposed start time and stores only `plan_block_id` (`catalog_id` is null). This mutual exclusivity is guarded by database constraint `ck_study_session_source`.
- The user must be an active member of the room when starting a session.
- Archived or soft-deleted rooms cannot start sessions.
- Starting a session checks room lifecycle and the caller's active membership through
  a narrow eligibility read. It does not lock or hydrate the room aggregate.
- A user may have at most one `ACTIVE` study session across all rooms, not one per room.
- Active-session expiry is calculated from current Study configuration. A timer
  becomes overdue at `started_at + planned duration + timer grace`; an open-ended
  session becomes overdue at `started_at + maximum open-session duration`. Equality
  is expired. Configuration changes affect sessions that remain `ACTIVE`.
- Expiry is lazy and requires no scheduler. Recovery, completion, and starting a new
  session persist an overdue session as `STALE`; active-session projections exclude
  overdue rows even before that transition is persisted. `staled_at` records when
  expiry was discovered. Staleness emits no Outbox event and contributes no XP,
  Ranking activity, planned-block progress, or reflection.
- Completion is terminal; completed sessions cannot be resumed.
- Completion retries by the owning user are idempotent. Open-ended sessions complete
  at backend receipt time. Timer completions are capped at their planned end, so the
  reconnect grace window never contributes study credit.
- Completion and `StudySessionCompleted` emission happen immediately, independently
  of reflection submission, so XP and Ranking never depend on the client remaining
  online after a session ends.
- Reflections do not block starting another session. An unanswered reflection is
  retained without a skip state; the frontend is responsible for prompting the user.
- A lesson/subject submission and follow-up answer are each immutable. Identical
  retries are idempotent, while conflicting retries fail.
- The follow-up question is the least frequently presented question for that user
  and lesson; ties are selected randomly. A presentation counts even when its answer
  remains pending. Custom lessons are balanced by normalized custom text.
- The global single-active-session rule should also be protected by a database constraint where supported.

### Semantic neutrality

- Room names and descriptions must not drive mission matching, subject
  classification, or XP eligibility.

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
- `StudyRoomConfigurationUpdated`
- `RoomOwnershipTransferred`

### Membership

- `StudyRoomJoinRequested`
- `UserJoinedStudyRoom`
- `StudyRoomJoinRequestRejected`
- `UserLeftStudyRoom`
- `UserRemovedFromStudyRoom`
- `RoomAdminAssigned`
- `RoomAdminRemoved`

### Sessions

- `StudySessionStarted`
- `StudySessionCompleted`

Event payloads must contain stable identifiers, occurred-at time, event ID, schema/version metadata where supported, and the facts consumers need without requiring access to Study's database. Event names describe completed domain facts, not commands.

## Incoming Integration Events

Study has no required incoming integration event for MVP. Future identity lifecycle
requirements may introduce application-layer handlers after their behavior is
explicitly defined.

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

- direct service calls from Study to Gamification, Ranking, Identity, or another module;
- importing another module's domain or persistence models;
- querying or updating another module's tables;
- publishing to the message broker directly from domain code;
- having another module write Study-owned state.

The approved exception is Study's synchronous call to Learning Directory's narrow
application-owned active-item lookup when starting a categorized session. Study
does not import catalog domain/persistence types, query catalog tables, or create a
cross-context foreign key.

Examples:

- Gamification may consume Study session facts and owns every decision and record related to granting XP.
- Ranking consumes Study events and owns leaderboard projections. Study does not update ranking tables.

No Study table has a foreign key to an Identity-owned table. A shared
PostgreSQL database does not transfer table ownership. Cross-context existence or
state validation must use the producing context's narrow public application
contract; Study never queries the producer's tables.

## HTTP Access

Public callers may discover active, visible rooms and fetch their current detail.
The room-detail response is a read projection containing the room ID, image, name,
description, join policy, capacity, active-member count, caller role, and an
invitation code for active members. Anonymous responses omit the caller role.
Authenticated responses include the caller role (or `null` when the caller is not
an active member). For approval-required rooms, authenticated responses also include
whether that caller has a pending join request; this field is omitted for anonymous
callers and for open rooms. A pending join-request count is included only for owners
and admins when the join policy is approval-required; it is omitted for all other
callers. A valid optional Identity token additionally permits an active
member to view hidden or archived rooms and a platform administrator to view all
room states. All mutations, membership/request lists, and personal session reads
require authentication; the room active-session summary is public for active
rooms.

Authenticated callers may also use `POST /rooms/names/query` to resolve a batch of
1–100 unique room IDs to `{room_id, name}` pairs. This is a deliberately narrow
name-only lookup exception: active, hidden, and archived rooms may be resolved by
any authenticated caller. Soft-deleted or unknown IDs cause the whole request to
return not found, and successful items preserve the request order.

Room discovery accepts one optional text input for both room-name search and exact
invitation-code lookup. A case-sensitive exact code match takes precedence over name
search and may reveal its single active room regardless of visibility;
the optional join-policy filter still applies. Otherwise, text performs a
case-insensitive substring search over discoverable room names. The authenticated
member-room list searches names only, includes hidden and archived rooms for
which the caller has an active membership, and excludes soft-deleted rooms.

Both room lists sort by newest creation by default and may instead sort descending by
active-member count or online-member count, with creation time and room ID as stable
tie-breakers. An online member is a user who has both an active room membership and
an active Study session in that room. List responses are read projections: newest
items contain room ID, name, and join policy; member-count items additionally contain
capacity and active-member count; online-member-count items additionally contain the
online-member count. Both list responses also include `total_count`, the number of
rooms matching the active filters before cursor and limit pagination is applied. My-room
items additionally include the room visibility (`VISIBLE` or `HIDDEN`) so clients can
distinguish rooms that are not publicly discoverable.

The public discovery list accepts an optional Identity token. When a valid token is
supplied, each discovery item includes `caller_status`: `member` for an active room
membership, `pending` for an active pending request to an approval-required room, and
`not_member` otherwise. Active membership takes precedence over request history.
Anonymous discovery responses omit `caller_status`; the authenticated my-room list
does not expose this field.

The `/v1/study` API exposes room discovery/creation/detail/editing, room joining by
room ID, membership listing/leaving/owner removal/role changes, pending-request
decisions, archive/soft-delete transitions, and session start/active/complete
operations. Room joining (`POST /rooms/{room_id}/join`), starting a session
(`POST /rooms/{room_id}/sessions`), completing a session (`POST /sessions/{session_id}/complete`),
getting the caller's active session (`GET /sessions/active`), and submitting or answering
reflections (`POST /sessions/{session_id}/reflection`, `POST /reflections/{reflection_id}/answer`)
strictly require a student account (`PlatformRole.USER`) and return HTTP 403 Forbidden
(`StudyAccessDenied`) for counselors or platform administrators. `GET /sessions/active`
only permits students to view their own active session. `POST /rooms/{room_id}/join` creates
membership immediately for an `OPEN` room or a pending request for an `APPROVAL_REQUIRED` room;
visibility does not change that behavior. `GET /rooms/{room_id}/sessions/active` is publicly
readable for every active room, including hidden rooms, and returns the active-member count plus the
five longest current sessions in complete elapsed minutes. It requires both an
active membership and an active session for a user to be counted. Archived,
soft-deleted, or missing rooms return not found. Completing a session returns its session ID. Submitting the lesson and
subjects at `POST /sessions/{session_id}/reflection` returns a reflection ID and
frontend-owned question key. `POST /reflections/{reflection_id}/answer` records one
validated answer key. There is no skip endpoint. User responses contain only the
latest room configuration, never audit snapshots.

Session start requires a mode and accepts an optional `catalog_id`; timer mode also
requires `planned_duration_minutes`, while open-ended mode forbids it. Start returns
the session ID, mode, planned duration, backend `started_at`, and currently calculated
`stale_at`. Active-session responses return the same recovery timing fields together
with the existing session data. A missing active session is represented by null data.
There is no session-history listing endpoint. Missing or inactive catalog
identifiers are reported as not found.

Planned session start accepts a Study Planning block ID instead of a caller-supplied
catalog ID. Study Planning resolves the authoritative catalog only for the owning
student and only while a `STUDY`, `REVIEW`, `VIDEO`, or `QUESTIONS` block's
half-open interval contains the start instant. `ACTIVITY`
never start sessions.

Study owns planned-block progress. Its batch endpoints accept 1–100 unique block
IDs, preserve request order, and return zero entries as well as whole completed
seconds at a UTC calculation instant. Only completed sessions for the requested
student and block contribute; active, generic, and foreign-user sessions do not.
The full completed-session duration contributes even when completion occurs after
the block end. Completion is `completed_seconds * 10 >= planned_seconds * 9`, and
raw progress is not capped.

Assigned counselors may use the counselor batch progress endpoint through
CounselorRelations' assignment lookup. Platform administrators may query their own
or any student's planned-block progress without counselor assignment.

Study also exposes study statistics through two read endpoints:
- `GET /statistics?period=weekly|monthly` returns total study minutes and an itemized breakdown for the authenticated student. This endpoint strictly requires a student account (`PlatformRole.USER`) and returns HTTP 403 Forbidden (`StudyAccessDenied`) for counselors or platform administrators.
- `GET /students/{student_id}/statistics?period=weekly|monthly` returns the same statistics breakdown for any requested student ID. It is accessible to any authenticated caller, but returns HTTP 404 Not Found (`StudyStudentNotFound`) if the target ID is not an active student (such as a counselor, platform administrator, or nonexistent account). Target student verification is performed via Identity's narrow application `ActiveStudentProfileLookup`.

Both endpoints calculate statistics in the `Asia/Tehran` timezone:
- `weekly`: returns 7 chronological items covering today and the preceding 6 days in `Asia/Tehran`, plus overall `total_minutes`.
- `monthly`: returns 4 chronological items covering the current calendar month and the preceding 3 calendar months in `Asia/Tehran`, plus overall `total_minutes`.

Only completed study sessions (`StudySessionStatus.COMPLETED`) contribute toward study minutes; duration is floored to completed whole minutes (`int(seconds / 60)`) and attributed to the session's `started_at` timestamp converted to `Asia/Tehran`. Missing days or months are zero-padded to guarantee complete and contiguous series.


## Transaction and Consistency Rules

- Aggregate state changes and their outbox records commit in one transaction.
- The current room update, immutable configuration snapshot, and Outbox fact commit
  in one transaction under the room-row lock.
- Consumers use event IDs or source transaction IDs for idempotency.
- Cross-module projections are eventually consistent.
- Capacity acceptance and global active-session enforcement require concurrency-safe database constraints/transactions in addition to domain checks.
- Reflection creation is serialized by the session-row lock and protected by a
  unique session constraint. Answering is serialized by the reflection-row lock.
- Reflection data remains internal to Study and is not copied into Outbox payloads.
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
