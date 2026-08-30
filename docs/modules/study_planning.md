# Study Planning Bounded Context

## Status

Approved domain specification for the Study Planning bounded context.

## Responsibility

Study Planning owns a student's daily plans, ordered todos, scheduled blocks,
authorship, and pre-day revision lifecycle. It does not own users,
counselor assignments, the Learning Directory, study rooms, or study sessions.

## Model and invariants

- A student may have one `SELF` and one `COUNSELOR` plan per Tehran calendar date.
- Only an Identity `USER` creates a self plan. Only the currently assigned
  counselor creates a counselor plan.
- A plan can be created, replaced, or hard-deleted only before 00:00
  `Asia/Tehran` on its target date. Only its creator may replace or delete it.
- A plan contains at least one todo or block. Todos preserve creator submission
  order and have stable identifiers for future reporting.
- Todo kinds are `WAKE_UP`, `SLEEP`, and `OTHER`. Wake and sleep are independently
  optional, may occur at most once each, and require a minute-aligned Tehran-local
  time. Any number of OTHER todos may occur; each requires nonblank text and may
  have a minute-aligned Tehran-local time.
- Todos are independent reminders. They do not constrain blocks and may coincide
  with blocks or one another.
- Blocks are optional, positive, minute-aligned, ordered, and non-overlapping.
  Gaps are allowed. Every block remains within the Tehran target date, although a
  block may end exactly at the following midnight using `end_time=00:00`.
- Blocks are direct semantic types: `ACTIVITY`, `STUDY`, `REVIEW`, `VIDEO`,
  `QUESTIONS`, and `QUESTION_REPORT`. Every block may carry an optional non-blank
  note.
- Activity blocks use `SCHOOL`, `CLASS`, `BREAKFAST`, `LUNCH`, `DINNER`, `REST`,
  or `OTHER` and contain no learning classification.
- `STUDY` and `REVIEW` require an active catalog ID and one of `TEXTBOOK`,
  `SUPPLEMENTARY_BOOK_LESSON`, or `CLASS_NOTES`. Only supplementary-book material
  may select zero or more unique active Learning Directory resources.
- `VIDEO` requires an active catalog ID and may select zero or more unique active
  Learning Directory instructors. Instructor-to-catalog association is not
  required.
- `QUESTIONS` requires an active catalog ID, `TEST` or `DESCRIPTIVE`, a mode of
  `EDUCATIONAL`, `PRACTICE`, `TIMED`, or `EXAM`, and an optional positive count.
  Both question types use the same origins: `SUPPLEMENTARY_BOOK_LESSON` or
  `EXAM_QUESTIONS`. Only a supplementary origin may select optional unique active
  resources.
- `QUESTION_REPORT` is an unlinked schedule reminder with no catalog or result
  fields. Any number may occur, but each must end by midnight following
  `plan_date`. Future report submission is allowed throughout that Tehran target
  date rather than only during the reminder interval.
- Persistence gives every block one shared timeline identity and stores common
  learning, semantic detail, resource, and instructor selections in internal
  one-to-one or association tables.
- `study_plan_blocks.kind` is the sole persistence discriminator. A `VIDEO` block
  needs no empty detail row: its catalog is stored in the common learning row,
  and its optional instructors reference that learning row directly.
- Persistence stores todos in creator order with kind-specific content constraints
  and at most one wake-up and sleep todo per plan.
- Replacements atomically replace the complete todo and block collections and are
  guarded by an expected revision through a conditional PostgreSQL update. The
  replacement decision loads only plan-root ownership, date, revision, and
  timestamp state, so concurrent child replacement cannot produce an inconsistent
  aggregate read. A stale replacement updates no row and returns a conflict without
  replacing child collections; replacement does not acquire an explicit exclusive
  read lock.
- Deletion loads only plan-root decision state for ownership, assignment, cutoff,
  and event creation; it does not hydrate todos, blocks, or semantic details. It
  uses lock-free `DELETE ... RETURNING`, and only the transaction that deletes the
  row records `StudyPlanDeleted`.
  Past/current-day plans and blocks remain immutable for later reporting.

## Cross-module contracts

Study Planning synchronously calls CounselorRelations' application-owned
`CounselorAssignmentLookup`, Learning Directory's bulk active catalog lookup, and
its bulk active resource/instructor lookup using the caller's transaction. It
stores external UUIDs without cross-context foreign keys.

Study Planning exposes the application-owned `PlannedStudyBlockLookup`. Study uses
it with the session transaction to resolve an owned `STUDY`, `REVIEW`, `VIDEO`, or
`QUESTIONS` block whose half-open window contains the proposed session start. The
result contains the authoritative catalog UUID. Study stores the block UUID
without a foreign key. Activity and question-report blocks never resolve.

## Events

`StudyPlanCreated`, `StudyPlanRevised`, and `StudyPlanDeleted` are schema-version-1
facts persisted to the Outbox with the aggregate transaction.

## HTTP API

Authenticated endpoints under `/v1/study-planning` create self and counselor
plans, retrieve lightweight plan summaries for one or more repeated `date` query
parameters, retrieve one complete plan by ID, replace a complete plan using an
expected revision, and delete a future plan. Summaries contain plan identity,
source, date, and ordered block times/kinds, with catalog IDs only for learning
blocks; they omit todos and semantic block details. Students can read both of their
plans; their currently assigned counselor can also read both. Administrators have
no implicit access. Write requests use Tehran-local calendar and clock values;
responses expose resolved UTC `scheduled_at`, `starts_at`, and `ends_at` instants
without redundant local-clock or timezone fields. Todo and block collections are
returned in their semantic order.

Report results, completion calculations, counts, failure reasons, and report notes
are intentionally deferred.

## Deployment

The semantic-block/todo migration intentionally resets Study Planning data and
clears Study session block references because legacy plan-level wake/sleep and
video/question rows cannot satisfy the new model. Pending Study Planning Outbox
records must be drained before deployment; terminal historical facts remain
retained.
