# Notifications Bounded Context

## Status

Approved MVP domain specification for Notifications.

## Responsibility and Boundary

Notifications owns in-app notification messages, administrator campaigns, sparse
read receipts, SMS campaign progress, channel dispatch, administrator-authored copy,
and automated-notification metadata contracts. It
stores Identity user identifiers without foreign keys and never reads Identity
tables. Identity remains the source of account status, role, phone number, and
activation time. Notifications does not own authentication or counselor,
achievement, or frozen-day business rules.

`SYSTEM` means a persisted in-app notification, not operating-system push.
Automated notifications use only `SYSTEM` in MVP. Administrator campaigns may use
`SYSTEM`, `SMS`, or both. The SMS boundary is an application-owned `SmsSender`
interface; MVP uses a console implementation and adds no external provider.

## Notification Model

Automated notification kinds are `ACHIEVEMENT_EARNED`,
`FROZEN_DAYS_REFILLED`, `STUDENT_INVITATION_RECEIVED`, and
`STUDENT_INVITATION_ANSWERED`, plus `COUNSELOR_RELATION_DISCONNECTED`,
`STUDY_ROOM_JOIN_REQUESTED`, `STUDY_ROOM_USER_JOINED`, `STUDY_ROOM_USER_LEFT`,
`STUDY_ROOM_USER_REMOVED_BY_ADMIN`, `STUDY_ROOM_JOIN_REQUEST_REJECTED_BY_ADMIN`, and `EXAM_ANALYSIS_COMPLETED`.

Administrator messages use `ADMIN_BROADCAST`. Automated notifications persist only
a stable kind and typed reference metadata; clients render their visible copy.
Each automated message belongs to one recipient. The pair of source event ID and
recipient ID is unique, allowing one fact to notify multiple recipients while
remaining idempotent under replay.
Notification kind is intentionally stored as a bounded string rather than a native
PostgreSQL enum because this discriminator expands whenever a notification is added.
The Python `NotificationKind` remains the validated application and API contract;
lifecycle enums with genuinely closed state sets continue using native enums.

Actionable notifications expose nullable `action_status` and `action_entity_id`
projection fields. Both are null for notifications without a frontend action.
`STUDENT_INVITATION_RECEIVED` and `STUDY_ROOM_JOIN_REQUESTED` are created with
`PENDING`, correlated by the invitation ID and join-request ID respectively.
Action status is persisted as a bounded string rather than a PostgreSQL enum so
additional states can be added without a database enum migration. The correlation
UUID is internal projection data; the same identifier remains in kind-specific
metadata for client navigation. When a student invitation is accepted or rejected,
Notifications creates an actionless answer notification for the student,
transitions the addressed counselor's or administrator's matching invitation
notification to `ACCEPTED` or `REJECTED`, and marks it read in one transaction.
When a competing invitation is canceled, Notifications transitions and reads the
matching recipient notification to `CANCELED` without sending another notification.
These handlers are idempotent and retry atomically when the original projection is
not yet available.
When a study-room join request is accepted, `UserJoinedStudyRoom` carries its
request ID; Notifications transitions the matching request projection to
`ACCEPTED` and marks it read. Rejection events similarly transition it to
`REJECTED` and mark it read. Direct joins have no request ID and do not finalize
an action. Action correlation IDs are unique within each notification kind.

The `NotificationOut.action_status` and `NotificationOut.metadata` fields in
`src/modules/notifications/entrypoint/api/v1/dtos.py` are the frontend-facing
action and metadata contract. `action_status` is null for actionless notifications
and otherwise uses the serialized `NotificationActionStatus` value. Whenever a new
`NotificationKind` or a new metadata field is
added, update that DTO's OpenAPI field description in the same change. The DTO
documentation must identify the serialized notification kind value, every
required metadata key, each value type, and any optional or conditional key.
Do not add a notification kind without updating both the domain metadata list
above and the response DTO documentation.

Stable automated metadata is:

- `ACHIEVEMENT_EARNED`: `achievement_code`, `achievement_level`.
- `FROZEN_DAYS_REFILLED`: `frozen_days`.
- `STUDENT_INVITATION_RECEIVED`: `invitation_id`, `student_id`.
- `STUDENT_INVITATION_ANSWERED`: `invitation_id`, `counselor_id`, `decision`.
- `COUNSELOR_RELATION_DISCONNECTED`: `student_id`, `counselor_id`, `disconnected_by`.
- `STUDY_ROOM_JOIN_REQUESTED`: `room_id`, `request_id`, `requester_id`.
- `STUDY_ROOM_USER_JOINED`: `room_id`, `user_id`, plus `accepted_by` when a room
  administrator accepted the request.
- `STUDY_ROOM_USER_LEFT`: `room_id`, `user_id`.
- `STUDY_ROOM_USER_REMOVED_BY_ADMIN`: `room_id`, `user_id`, `removed_by`.
- `STUDY_ROOM_JOIN_REQUEST_REJECTED`: `room_id`, `request_id`.
- `STUDY_ROOM_JOIN_REQUEST_REJECTED_BY_ADMIN`: `room_id`, `request_id`,
  `requester_id`, `rejected_by`.
- `EXAM_ANALYSIS_COMPLETED`: `exam_analysis_id`, `student_id`.

Administrator broadcasts use one shared message and campaign row. The MVP audience
is `ALL_ACTIVE`, meaning every user, counselor, and administrator active when the
campaign is published. Later activations are excluded. In-app fan-out never creates
one message row per recipient. Read receipts are sparse and are created only when a
recipient explicitly marks a visible message read.

## Identity Contract

Identity exposes the narrow `NotificationRecipientDirectory` application contract.
It returns one active recipient or a bounded page of active recipients containing
only user ID, role, phone number, and activation timestamp. Notifications translates
the user ID at the boundary and does not persist phone numbers. The contract may be
used by the Notifications HTTP composition and dedicated worker; it does not expose
Identity repositories, ORM mappings, or unrestricted account queries.

## Events and Idempotency

Notifications consumes `AchievementEarned`, `FrozenDaysRefilled`,
`StudentInvitedCounselor`, `StudentInvitationAccepted`,
`StudentInvitationRejected`, `StudentInvitationCancelled`,
`CounselorRelationDisconnected`, `ExamAnalysisCompleted`, `StudyRoomJoinRequested`,
`UserJoinedStudyRoom`, `UserLeftStudyRoom`, `UserRemovedFromStudyRoom`, and
`StudyRoomJoinRequestRejected`. A room join request

targets the `owner_id` captured by Study when the request occurred; a legacy event
without that additive field produces no notification. A direct open-room join
notifies the owner captured at admission time. An accepted join request notifies
that owner only when a different room administrator accepted it, and includes
`accepted_by`; an owner accepting a request never receives a notification for their
own action. Legacy joined events without an owner produce no notification. A
member departure notifies the captured owner unless the owner departed; legacy
leave events without an owner produce no notification. An admin removal notifies
the captured owner with `removed_by`; owner removals and legacy removal events
produce no notification. A
rejection always notifies the requester. It also notifies the owner captured at
rejection time when a different moderator rejected the request, including that
moderator's ID; legacy rejection events without an owner notify only the requester.
The source event UUID is a durable natural idempotency key committed with the
message. Delivery remains safe under the Events
module's at-least-once semantics.

## Campaign Delivery

Campaign creation returns immediately. A system-only campaign is complete at
creation. Campaigns containing SMS are claimed by a dedicated Notifications worker
using PostgreSQL leases, fencing, bounded recipient pages, and retry state. Each SMS
uses `<campaign_id>:<user_id>` as its idempotency key. A successful page checkpoints
its last recipient and processed count. A crash may repeat a page, so future real
providers must honor that idempotency key. Terminal failures retain a safe error for
administrator inspection.

## HTTP API

Authenticated accounts list newest-first in-app notifications with cursor and limit,
optionally filtering to unread notifications. The list response includes the total
number of currently visible unread notifications independently of pagination and
the unread filter. Authenticated accounts read one visible detail and idempotently
mark it read. Inaccessible notification
identifiers are reported as not found. Automated notification responses expose
`kind` and `metadata`, not `title` or `body`; clients own copy rendering. Platform
administrators create campaigns and read campaign delivery status. SMS-only
campaigns never appear in user notification reads. There is no deletion, expiry,
scheduling, or read reversal in MVP. Authenticated accounts may also idempotently
mark all currently visible unread notifications as read in one request; the bulk
operation returns no notification data or affected-row count.
