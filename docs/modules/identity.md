# Identity Bounded Context

## Status

Approved domain specification for the Identity bounded context.

## Responsibility

Identity owns user accounts, identity profiles, platform roles, credentials,
account activation, registration-referral invitation relationships, authentication
tokens, and the
temporary OTP challenge used to activate a newly registered account. It does not
own Study membership, XP, ranking, or notifications beyond selecting an OTP
delivery adapter.

## Reference Module Structure

Identity is the reference filesystem shape for bounded contexts that own business
behavior. Study, Gamification, and future business modules should use the same four
layers and standard filenames unless their approved module specification explains a
real exception. Events is a coordination module and retains the different structure
defined by `docs/modules/events.md`.

```text
src/modules/identity/
├── domain/
│   ├── errors.py
│   ├── events.py
│   ├── types.py
│   ├── user.py
│   └── value_objects.py
├── application/
│   ├── errors.py
│   ├── event_handlers.py
│   ├── models.py
│   └── services.py
├── infra/
│   ├── db_models.py
│   ├── repository.py
│   ├── jwt.py
│   ├── notifier.py
│   ├── otp.py
│   └── password_encryptor.py
└── entrypoint/
    └── api/v1/
        ├── dependencies.py
        ├── dtos.py
        └── router.py
```

The standard is about responsibility and dependency direction, not creating empty
files. A module without incoming events omits `event_handlers.py`; a module without
read-specific orchestration may omit `queries.py`; external adapter files are named
after the capability they implement.

### Domain layer

- `types.py` owns Identity-specific `NewType` identifiers.
- `value_objects.py` owns validated scalar concepts such as `PhoneNumber`.
- `user.py` owns the aggregate, its state transitions, and invariants.
- `events.py` owns immutable past-tense facts recorded by the aggregate.
- `errors.py` owns domain failures caused by invalid values, state, or actions. Its
  concrete failures inherit the shared `DomainError` and define stable,
  human-readable default messages.
- `domain/__init__.py` is the deliberate domain API and exports public identifiers,
  value objects, enums, aggregate types, errors, and event contracts.

Domain has no dependency on application, infrastructure, FastAPI, SQLAlchemy,
Redis, JWT, bcrypt, configuration, or the Outbox.

### Application layer

- `models.py` owns use-case commands, results, query views, OTP verification records,
  token pairs, and the authenticated `TokenIdentity` record.
- `services.py` coordinates transactions and use cases. It invokes domain behavior,
  persists aggregate state, collects domain events, and writes Outbox rows in the
  same PostgreSQL transaction.
- `errors.py` owns stable use-case failures that entrypoints translate to transports.
  They inherit `IdentityApplicationError`, never `DomainError`.
- `event_handlers.py` is the discoverable boundary for incoming events. Identity's
  OTP handlers compose the repository, OTP adapter, codec, and notifier using the
  shared dependencies in `EventHandlerContext`.
- `application/__init__.py` exports the supported command/query surface but does not
  export handler functions or infrastructure implementations.

Application code contains orchestration, not HTTP concerns, SQL statements, Redis
scripts, password/JWT algorithms, or domain invariants. Dependency graphs must remain
acyclic: do not make application and infrastructure import each other's package APIs.
Application services use concrete module-owned infrastructure adapters by default,
and those adapters keep returned records out of application. Do not add an interface
for an intra-context dependency unless the project owner explicitly requests it. An
approved synchronous call between bounded contexts is different: the producing
context exposes a narrow application-owned interface, and the consumer depends on
that interface without importing the producer's concrete service or internals.

### Error hierarchy and messages

The shared `MessageError` supplies message storage, a `default_message` fallback,
and meaningful string conversion without assigning layer ownership. `DomainError`
inherits that behavior for domain failures. Each business context independently
defines an application-error root inheriting `MessageError`; Identity's root is
`IdentityApplicationError`. Application errors must not inherit `DomainError`, even
when both families are translated by the same entrypoint.

Every concrete domain and application error defines a stable, human-readable,
client-safe default message. A caller may provide a more specific safe message.
Entrypoints remain responsible for mapping typed errors to HTTP status codes and may
expose `str(error)` only when that message is suitable for clients. This hierarchy
and message convention is the reference for Study, Gamification, Ranking,
and future bounded contexts.

### Infrastructure layer

- `db_models.py` maps Identity-owned PostgreSQL tables and constraints.
- `repository.py` executes explicit SQLAlchemy statements and maps between ORM rows
  and domain objects without mutating ORM instances.
- `password_encryptor.py`, `jwt.py`, `otp.py`, and `notifier.py` implement algorithms
  and external I/O owned by Identity.
- `infra/__init__.py` exposes adapters for module composition; it is not a public API
  for other bounded contexts.

ORM mappings must match the Alembic schema exactly. Identity enums are typed as
`Mapped[PlatformRole]` and `Mapped[AccountStatus]` and use SQLAlchemy's direct native
enum mapping. PostgreSQL stores uppercase enum member names, while Python and HTTP
representations continue to expose lowercase `StrEnum.value` strings.

Redis stores only Identity-owned keys under the `identity:otp:` namespace. The shared
Redis client and pool are process-scoped; Identity adapters may use them but must not
close them. FastAPI and the Events worker close their process's client at shutdown.

### Entrypoint layer

- `dependencies.py` is the HTTP composition root. It reads configuration and injects
  the session maker, shared Redis client, repositories, codecs, and `AuthService`.
- `dtos.py` contains only HTTP request and response schemas.
- `router.py` validates transport input, manages cookies, invokes application use
  cases, and maps typed failures to HTTP responses.
- `entrypoint/__init__.py` exports the versioned router deliberately for application
  setup. `api/v1/__init__.py` may export that router when callers import the versioned
  API package; otherwise it remains intentionally empty.

Routers do not issue SQL, call Redis, mutate aggregates, construct repositories, or
contain business policy. Cookie flags and paths are transport configuration; token
meaning, account eligibility, and OTP rules remain below the entrypoint.

### Public APIs and cross-module use

Other bounded contexts may import Identity's exported event dataclasses solely as
integration contracts. They must not import Identity aggregates, application
services, repositories, ORM models, or infrastructure adapters. Authentication
principal propagation is an entrypoint/shared-security concern and must not grant
another context access to Identity persistence or domain behavior.

Avoid compatibility modules that re-export application or infrastructure types from
the Identity package root. New callers should import the deliberate owning-layer API,
and obsolete aliases should be removed through an explicit migration rather than
expanded into a second public surface.

## Account Model

`User` is the aggregate root for completed identities, and `Registration` owns the
incomplete onboarding lifecycle. Both use Identity-owned tables.
`identity_accounts` stores credentials and lifecycle state;
`identity_profiles` stores names, avatar selection, the student's external
curriculum ID when applicable, the user's invitation code, and the immutable
inviter relationship. A
completed user has a stable `UserId`, canonical Iranian mobile number, first and
last name, password hash, fixed platform role, account status, and timezone-aware
UTC timestamps. Before completion, the account row also acts as the unique phone
reservation for the registration aggregate; it has no role or profile row.

Platform roles are `USER`, `COUNSELOR`, and `ADMIN`. Registration accepts `student`
and `counselor`, mapping `student` to `USER`. `ADMIN` remains trusted-only.
Counselors currently follow the same lifecycle and non-admin authorization policy
as users. Roles are fixed code values rather than database-managed records. Account
statuses are `PENDING_ACTIVATION`, `PROFILE_COMPLETION_PENDING`, and `ACTIVE`. New
registrations are pending phone verification, advance to profile completion after
OTP verification, and become active only when the profile is valid and persisted.
Incomplete registrations cannot authenticate as users.

Identity persists the first activation time as a timezone-aware UTC `activated_at`
value. Pending accounts have no activation time and active accounts always have one.
Identity exposes a narrow `NotificationRecipientDirectory` application contract to
Notifications. It can return one active recipient or a bounded page active at a
specified cutoff, containing only user ID, role, phone number, and activation time.
Notifications may not access Identity persistence directly and may not retain phone
numbers.

Iranian mobile numbers may be supplied as `09xxxxxxxxx`, `989xxxxxxxxx`, or
`+989xxxxxxxxx` and are stored as `+989xxxxxxxxx`. Names must be non-empty after
trimming. Passwords must contain at least eight characters and no more than 72
UTF-8 bytes so bcrypt never silently truncates credentials.

## Invitations

Every account owns a unique, reusable, non-rotating 12-character uppercase
invitation code. An optional referral code supplied during registration is
normalized case-insensitively and, when present, must be owned by an active account;
pending accounts cannot invite. The resulting inviter relationship is immutable.
Accounts registered without a referral have no inviter. Historical accounts receive
codes during migration without fabricated inviter relationships.

An invitation counts only when the invited account becomes active at profile
completion. Activation records `InvitedUserActivated` in addition to
`UserActivated`. The new fact contains inviter and invitee identifiers so consumers
never query Identity tables. Authenticated users may retrieve their code and
activated-invite count from the `/users/me/invitation` read endpoint. These
invitations are registration referrals only. Counselor-to-student invitations and
assignments belong to CounselorRelations.

## Counselor Lookup Contract

Authenticated students (`USER` role) may perform an exact-phone lookup for an
active `COUNSELOR` or `ADMIN` via `POST /v1/users/lookup`. The HTTP response
contains the counselor's user ID, full name, and avatar. Invalid phones are
rejected with 400 Bad Request, while missing, inactive, and non-counselor/non-admin
accounts are treated as not found (404). Requesters without the student role
receive 403 Forbidden. The endpoint is protected against brute-force enumeration
by a Redis-backed fixed-window rate limiter keyed by student user ID.

Authenticated counselors and admins may also retrieve an active student's current
curriculum UUID through `GET /v1/users/{user_id}/curriculum`. The lookup does not
require a counselor assignment. Missing, inactive, and non-student accounts are all
treated as not found, and the response exposes no other profile data.

Identity exposes `ActiveStudentProfileLookup` exclusively to CounselorRelations for
initializing its assigned-student search projection. The transaction-scoped contract
returns an active student's ID, names, curriculum UUID, and Identity update timestamp
under a shared read. It exposes no aggregate, credential, phone number, ORM model,
or repository.

Identity exposes `CounselorInvitationRecipientLookup` exclusively to
CounselorRelations. Given a user UUID and the caller's transaction, it reports
whether the account is active and has the `COUNSELOR` or `ADMIN` role under a shared
read. It exposes no aggregate, credential, profile, phone number, ORM model, or
repository.

Identity additionally exposes `StudentCurriculumLookup`. Given an active student
UUID and the caller's transaction, it returns only the student's current curriculum
UUID. Study Planning and Exam Analysis are explicitly approved consumers. The
contract exposes no Identity aggregate, profile record, or persistence type.

Identity exposes the public `POST /v1/users/profiles/resolve` endpoint for resolving
active completed user profiles for display. The request accepts 1–100 user IDs and
the response contains each resolved ID, avatar, and composed full name. Duplicate
IDs are returned once in first-seen request order. If any submitted ID is unknown,
inactive, incomplete, or has no avatar, the whole request returns not found rather
than a partial result. The endpoint has no authentication requirement and does not
expose phone numbers, roles, or other account data.

## Registration and OTP Activation

Registration start accepts a phone number and password. It creates the
pending registration account and `RegistrationStarted` Outbox record in one
PostgreSQL transaction. The event contains the reserved user ID and an opaque
challenge ID, but no password, phone number, or OTP. An asynchronous Identity-owned
handler loads the registration and issues the OTP through the configured notifier.

Registration progress is a server-derived `next_action`, never a stored frontend
step number. `PENDING_ACTIVATION` maps to `verify_phone`, while
`PROFILE_COMPLETION_PENDING` maps to `complete_profile`. Exact progress is returned
only after a matching password, successful OTP verification, or a valid scoped
registration-session cookie. A phone number by itself does not authorize progress
disclosure.

Submitting a different password for an incomplete registration rotates the OTP and
stores only a candidate password hash. Successful verification atomically promotes
that hash; an unverified request never changes the credential. The registration
session is a signed, HTTP-only, registration-scoped cookie. It uses the refresh-token
expiry window but is rejected by access and refresh token decoders.

The OTP is a numeric code derived with HMAC-SHA256 from a dedicated secret and the
opaque challenge ID. Redis stores only temporary challenge ownership, a code
digest, attempt state, delivery event identity, and expiry. PostgreSQL remains the
system of record.

The browser carries the challenge ID in an HTTP-only cookie. Verification accepts
only the code. It validates the challenge atomically in Redis, marks the phone as
verified in PostgreSQL, issues the scoped registration session, and invalidates the
challenge after the database transaction commits. A database failure leaves the
challenge retryable.

Profile completion requires avatar, first name, last name, and a public role of
`student` or `counselor`; `student` maps to the internal `USER` platform role.
Students must provide a selectable `curriculum_id`. Counselors must omit it.
Identity owns only its typed external UUID reference and has no foreign key to
Learning Directory. It synchronously calls Learning Directory's application-owned
`CurriculumLookup` in the registration transaction; unknown, inactive, or invalid
selections are rejected before activation. Completion creates the profile, marks
the account active, records
`UserActivated` and, when applicable, `InvitedUserActivated`, and issues normal
authentication tokens in the same application workflow. Consumers therefore never
observe an activated user with an incomplete profile.

`POST /v1/auth/registration/start`, `POST /v1/auth/registration/otp/verify`,
`GET /v1/auth/registration/current`, and `PUT /v1/auth/registration/profile` are the sole
registration HTTP flow. Repeating registration start performs the authenticated or
OTP-backed resume and resend behavior; there is no separate resend endpoint.
Verification attempts, resend cooldown, resend window, code length, and TTL are
configuration-driven.

The former `/auth/register`, `/auth/otp/verify`, and `/auth/otp/resend` endpoints are
retired and must not be exposed. Deployments must migrate or otherwise resolve any
legacy pending accounts before removing the old HTTP flow so those accounts are not
left unable to complete activation.

An active student may read or replace the current selection through authenticated
`GET /v1/users/me/curriculum` and `PUT /v1/users/me/curriculum`. Replacement is
last-write-wins and idempotent, and the new curriculum must currently be selectable.
Counselors and administrators cannot assign themselves a student curriculum.
Changing a curriculum does not rewrite historical plans or exam analyses.
An effective curriculum replacement records `StudentProfileChanged` with the
student's complete names and current curriculum UUID. Replacing a curriculum with
the same UUID is an idempotent no-op. CounselorRelations consumes this fact to keep
its non-authoritative search projection current. Any future name-edit workflow must
record the same complete-snapshot fact.

## Authentication

Unknown users and invalid passwords produce the same authentication failure.
Pending users cannot log in. Refresh-token claims identify the user but do not
remain authoritative for status or role: refresh reloads the current account and
issues claims from current state.

Authenticated users may retrieve their avatar string from the
`GET /users/me/avatar` read endpoint.

Refresh tokens are stateless for this version. Logout removes the browser cookie;
server-side token revocation, session persistence, and reuse detection are not
defined by this specification.

## Domain Events

- `RegistrationStarted`: a registration reserved its phone number and
  requested its initial OTP challenge.
- `RegistrationOTPRequested`: an incomplete registration requested a
  replacement OTP challenge.
- `UserActivated`: the account completed its first transition to active. This is
  the public fact Gamification consumes to initialize its profile.
- `StudentProfileChanged`: an active student's projected names or curriculum changed.
  The schema-version-1 fact contains a complete student-profile snapshot for
  idempotent projection consumers.
- `InvitedUserActivated`: an invited account completed its first activation and
  credits its inviter. It contains both inviter and invitee identifiers.

These are immutable public event contracts and use schema version 1. Their handlers
are idempotent and tolerate at-least-once and out-of-order delivery.

`UserRegistered` and `UserOTPResendRequested` are retired legacy facts and are no
longer produced. Their schema-version-1 dataclasses and registered handlers remain
temporarily available only to deserialize and finish pending or replayed Outbox
records whose persisted event and handler identities cannot safely disappear in the
same deployment as the HTTP producers. Remove this compatibility code only after
the relevant Outbox events and deliveries are terminal and replay is no longer
required.

## Transaction and Boundary Rules

- User changes and their Outbox records commit in the same PostgreSQL transaction.
- Domain code does not hash passwords, encode tokens, access Redis/PostgreSQL, or
  deliver messages.
- Application services own transactions and coordinate ports.
- Infrastructure adapters own SQLAlchemy, bcrypt, JWT, Redis, and console/SMS I/O.
- HTTP handlers validate transport data, invoke use cases, manage cookies, and map
  typed Identity errors without containing business rules.
