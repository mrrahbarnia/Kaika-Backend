# CounselorRelations Bounded Context

## Status

Approved domain specification for the CounselorRelations bounded context.

## Responsibility

CounselorRelations owns student-to-counselor invitations, their decisions, and the
current exclusive counselor assignment for a student. It does not own accounts,
phone numbers, names, curricula, platform roles, authentication, external
notifications, or study activity. It owns a non-authoritative student-profile read
projection containing the minimum Identity data needed to list and filter assigned
students. Identity user identifiers are translated into CounselorRelations
identifiers and are stored without cross-context foreign keys.

## Identity Boundary

Identity exposes an authenticated exact-phone lookup for counselors and admins. It
returns an active student's user ID and names. That lookup is separate from the
student-initiated invitation flow. CounselorRelations never receives or persists
the phone number.

CounselorRelations is explicitly approved to synchronously call Identity's narrow
`ActiveStudentProfileLookup` application contract when a student creates an
invitation. The
contract accepts only a user UUID and returns the active student's names, curriculum
UUID, and source update timestamp. Its shared read prevents a concurrent Identity
profile update from being lost while the relation and projection are committed. The
caller supplies its transaction; CounselorRelations must not import Identity domain
or persistence models, query Identity tables, or create an Identity foreign key.

The projection is created or repaired with the first invitation and stores the
composed full name, a Persian-aware normalized search name, and curriculum UUID.
Identity remains authoritative. CounselorRelations consumes `StudentProfileChanged`
with at-least-once delivery and accepts only a newer source timestamp/event ID.
Projection columns are not aggregate state and do not participate in relation
invariants.

CounselorRelations is also explicitly approved to synchronously call Identity's
narrow `CounselorInvitationRecipientLookup` application contract when creating an
invitation. Given a user UUID and the caller's transaction, it reports whether the
account is active and has the `COUNSELOR` or `ADMIN` role under a shared read. It
exposes no Identity aggregate, credential, profile, ORM model, or repository.

For grade filtering, CounselorRelations may call Learning Directory's narrow
`CurriculumLookup` operation that validates active grade UUIDs and returns all
retained curricula associated with them. CounselorRelations stores no grade or
Learning Directory foreign key.

CounselorRelations also exposes the application-owned `CounselorAssignmentLookup`.
Study Planning, Study's assigned-student planned-block progress query, and Exam
Analysis' completed-report and completed-analysis list queries are approved to call
it with the caller's transaction when current assignment is required for
authorization. The lookup exposes `is_assigned` and `get_assigned_at` (returning
`assigned_at` timestamp if currently assigned) for single-student checks. Notifications
event handlers are approved to call its `find_counselor_for_student` operation in the
caller's transaction to resolve the assigned counselor recipient. The result contains no
relation model.

The lookup also exposes bounded batch operations returning the subset of up to 100
submitted student IDs currently assigned to one counselor (`assigned_student_ids`),
as well as `assigned_student_assignments` returning `{student_id: assigned_at}` for
currently assigned students. Study Planning and Exam Analysis use these for student-card
and unread-status batch reads without issuing one assignment query per student. Consumers
reject the entire request unless every submitted ID is in the returned subset.

## Model and Invariants

- `StudentCounselorRelation` is the aggregate and concurrency boundary for one
  student.
- A student may send competing pending invitations up to a configurable maximum
  (default 5, configured via `COUNSELOR_RELATIONS__MAX_PENDING_INVITATIONS`) but at
  most one pending invitation to the same counselor or administrator.
- A student may have at most one accepted counselor assignment.
- Assigned students cannot send new invitations.
- Only the addressed counselor or administrator may accept or reject a pending
  invitation.
- Acceptance assigns the addressed counselor or administrator and cancels all
  competing pending invitations atomically.
- Rejection is terminal but does not prevent a later new invitation.
- A relation may be disconnected by either the assigned student or the assigned counselor. Disconnection transitions the accepted invitation to `DISCONNECTED`, clears the student's current counselor assignment, and allows the student to send new invitations. Transfer is not defined.

Student state lives on one stable row that is locked for invitation creation, decisions, and disconnection. Invitation rows retain terminal history. PostgreSQL partial uniqueness enforces the pending-pair and accepted-student invariants in addition to domain validation.

## Events and Transactions

The aggregate records `StudentInvitedCounselor`, `StudentInvitationAccepted`,
`StudentInvitationRejected`, `StudentInvitationCancelled`, and
`CounselorRelationDisconnected`. Application services persist aggregate changes and
schema-version-1 Outbox rows in the same transaction. These event identities and
payloads are public deployment contracts.

## HTTP API

All endpoints require Identity authentication. Students may create invitations for
active counselors or administrators and list all their sent invitations, optionally
filtered to one invitation status. Omitting the status filter returns every status.
Students may cancel their pending invitations via
`POST /v1/counselor-relations/invitations/{invitation_id}/cancel`.
Counselors and administrators may list invitations addressed to their own user ID,
optionally filtered to one invitation status. Omitting the filter returns every
status.
The received-invitation list includes each student's current projected full name and
curriculum UUID and supports the same Persian-aware full-name substring search as
the assigned-student list.
They may accept or reject pending invitations and list student IDs assigned to their
own user ID. Within CounselorRelations, an administrator performing these actions is
represented by the existing `CounselorId`; administrators receive no
global-assignment or other dashboard privileges. The assigned-student list returns
the projected full name and curriculum UUID, supports Persian-aware full-name
substring search and multi-grade filtering, remains ordered by newest assignment,
and includes the total number of matching assigned students before cursor
pagination. Students may check whether they have an assigned counselor. Students may
disconnect their assigned counselor via `DELETE /v1/counselor-relations/counselor`.
Counselors and administrators may disconnect an assigned student via
`DELETE /v1/counselor-relations/students/{student_id}`.
Other responses contain relation identifiers, state, and UTC timestamps, with cursor
pagination for lists.

An in-app persisted record is the complete meaning of sending an invitation in this
version; SMS, email, and push delivery are outside this context.

