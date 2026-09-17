# CounselorRelations Bounded Context

## Status

Approved domain specification for the CounselorRelations bounded context.

## Responsibility

CounselorRelations owns counselor-to-student invitations, their decisions, and the
current exclusive counselor assignment for a student. It does not own accounts,
phone numbers, names, platform roles, authentication, external notifications, or
study activity. Identity user identifiers are translated into CounselorRelations
identifiers and are stored without cross-context foreign keys.

## Identity Boundary

Identity exposes an authenticated exact-phone lookup for counselors and admins. It
returns an active student's user ID and names, but CounselorRelations never receives
or persists those names or the phone number.

CounselorRelations is explicitly approved to synchronously call Identity's narrow
`StudentEligibilityLookup` application contract when creating an invitation. The
contract accepts only a user UUID and reports whether it identifies an active
`USER`. The caller supplies its transaction; CounselorRelations must not import
Identity domain or persistence models, query Identity tables, or create an Identity
foreign key.

CounselorRelations also exposes the application-owned `CounselorAssignmentLookup`.
Study Planning and Study's assigned-student planned-block progress query are
approved to call it with the caller's transaction when current assignment is
required for authorization. The result contains no relation model.

## Model and Invariants

- `StudentCounselorRelation` is the aggregate and concurrency boundary for one
  student.
- A student may have many competing pending invitations but at most one pending
  invitation from the same counselor.
- A student may have at most one accepted counselor assignment.
- Assigned students cannot receive new invitations.
- Only the addressed student may accept or reject a pending invitation.
- Acceptance assigns the sending counselor and cancels all competing pending
  invitations atomically.
- Rejection is terminal but does not prevent a later new invitation.
- Invitations do not expire. Revocation, unassignment, and transfer are not defined.

Student state lives on one stable row that is locked for invitation creation and
decisions. Invitation rows retain terminal history. PostgreSQL partial uniqueness
enforces the pending-pair and accepted-student invariants in addition to domain
validation.

## Events and Transactions

The aggregate records `StudentInvitedByCounselor`,
`CounselorInvitationAccepted`, `CounselorInvitationRejected`, and
`CounselorInvitationCancelled`. Application services persist aggregate changes and
schema-version-1 Outbox rows in the same transaction. These event identities and
payloads are public deployment contracts.

## HTTP API

All endpoints require Identity authentication. Counselors may create invitations,
list pending sent invitations, and list assigned student IDs. Users may check
whether they have an assigned counselor, list their pending received invitations,
and accept or reject them. Admins may list student IDs assigned to their own user ID,
allowing an admin who also acts as a counselor to use the same assigned-students
view. Admins have no CounselorRelations mutation, invitation, global-assignment,
or other dashboard privileges. Responses contain relation identifiers, state, and
UTC timestamps only, with cursor pagination for lists.

An in-app persisted record is the complete meaning of sending an invitation in this
version; SMS, email, and push delivery are outside this context.
