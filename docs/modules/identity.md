# Identity Bounded Context

## Status

Approved domain specification for the Identity bounded context.

## Responsibility

Identity owns user accounts, platform roles, credentials, account activation,
authentication tokens, and the temporary OTP challenge used to activate a newly
registered account. It does not own profiles, Study membership, XP, ranking, or
notifications beyond selecting an OTP delivery adapter.

## Account Model

`User` is the aggregate root. A user has a stable `UserId`, canonical Iranian
mobile number, first and last name, password hash, fixed platform role, account
status, and timezone-aware UTC timestamps.

Platform roles are `USER` and `ADMIN`. They are fixed code values rather than
database-managed records. Account statuses are `PENDING_ACTIVATION` and `ACTIVE`.
New registrations are pending and cannot authenticate until OTP verification.

Iranian mobile numbers may be supplied as `09xxxxxxxxx`, `989xxxxxxxxx`, or
`+989xxxxxxxxx` and are stored as `+989xxxxxxxxx`. Names must be non-empty after
trimming. Passwords must contain at least eight characters and no more than 72
UTF-8 bytes so bcrypt never silently truncates credentials.

## Registration and OTP Activation

Registration creates the pending user and `UserRegistered` Outbox record in one
PostgreSQL transaction. The event contains the user ID and an opaque challenge ID,
but no password, phone number, or OTP. An asynchronous Identity-owned handler loads
the user and issues the OTP through the configured notifier.

The OTP is a numeric code derived with HMAC-SHA256 from a dedicated secret and the
opaque challenge ID. Redis stores only temporary challenge ownership, a code
digest, attempt state, delivery event identity, and expiry. PostgreSQL remains the
system of record.

The browser carries the challenge ID in an HTTP-only cookie. Verification accepts
only the code. It validates the challenge atomically in Redis, activates the user
in PostgreSQL, and invalidates the challenge after the database transaction
commits. A database failure leaves the challenge retryable. Re-verifying an
already-active user is idempotent.

Resend accepts a phone number and returns a generic response whether or not a
pending account exists. For an eligible pending user it rotates the challenge and
records `UserOTPResendRequested`. Verification attempts, resend cooldown, resend
window, code length, and TTL are configuration-driven.

## Authentication

Unknown users and invalid passwords produce the same authentication failure.
Pending users cannot log in. Refresh-token claims identify the user but do not
remain authoritative for status or role: refresh reloads the current account and
issues claims from current state.

Refresh tokens are stateless for this version. Logout removes the browser cookie;
server-side token revocation, session persistence, and reuse detection are not
defined by this specification.

## Domain Events

- `UserRegistered`: a pending account was created and its initial OTP challenge
  was requested.
- `UserOTPResendRequested`: a pending user requested a replacement challenge.
- `UserActivated`: the account completed its first transition to active. This is
  the public fact Gamification consumes to initialize its profile.

These are immutable public event contracts and use schema version 1. Their handlers
are idempotent and tolerate at-least-once and out-of-order delivery.

## Transaction and Boundary Rules

- User changes and their Outbox records commit in the same PostgreSQL transaction.
- Domain code does not hash passwords, encode tokens, access Redis/PostgreSQL, or
  deliver messages.
- Application services own transactions and coordinate ports.
- Infrastructure adapters own SQLAlchemy, bcrypt, JWT, Redis, and console/SMS I/O.
- HTTP handlers validate transport data, invoke use cases, manage cookies, and map
  typed Identity errors without containing business rules.
