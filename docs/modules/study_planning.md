# Study Planning Bounded Context

## Status

Approved domain specification for the Study Planning bounded context.

## Responsibility

Study Planning owns a student's daily plans, ordered todos, scheduled blocks,
authorship, and pre-day revision lifecycle. It does not own users,
counselor assignments, the Learning Directory, study rooms, or study sessions.

## Model and invariants

- A student may have one `SELF` plan per Tehran calendar date for itself, and may
  also have one `COUNSELOR` plan per date. Counselors and administrators do not have
  daily study plans for themselves.
- Only a student may create a self plan (`POST /v1/study-planning/plans/self`).
  Only a counselor or administrator currently assigned to a student may create a
  counselor plan for that student (`POST /v1/study-planning/students/{student_id}/plans`).
  Counselors and administrators cannot create study plans for themselves.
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
- Blocks are direct semantic types: `ACTIVITY`, `STUDY`, `REVIEW`, `VIDEO`, and
  `QUESTIONS`. Every block may carry an optional non-blank
  note.
- Activity blocks use `SCHOOL`, `CLASS`, `BREAKFAST`, `LUNCH`, `DINNER`, `REST`,
  or `OTHER` and contain no learning classification.
- `STUDY` and `REVIEW` require an eligible catalog ID and one of `TEXTBOOK`,
  `SUPPLEMENTARY_BOOK_LESSON`, or `CLASS_NOTES`. Only supplementary-book material
  may select zero or more unique active Learning Directory resources.
- `VIDEO` requires an eligible catalog ID and may select zero or more unique active
  Learning Directory instructors. Instructor-to-catalog association is not
  required.
- `QUESTIONS` requires an eligible catalog ID, `TEST` or `DESCRIPTIVE`, a mode of
  `EDUCATIONAL`, `PRACTICE`, `TIMED`, or `EXAM`, and an optional positive
  `suggested_question_count`.
  Both question types use the same origins: `SUPPLEMENTARY_BOOK_LESSON` or
  `EXAM_QUESTIONS`. Only a supplementary origin may select optional unique active
  resources.
- Persistence stores each block as one row. The root row keeps only identity,
  ownership, schedule times, and kind.
  `details` JSONB stores all kind-specific values, including notes, catalog and
  resource identifiers, instructors, materials, activities, and question fields.
- `study_plan_blocks.kind` is the persistence discriminator, and database check
  constraints enforce each kind's required JSON shape.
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
`CounselorAssignmentLookup`, Identity's `StudentCurriculumLookup`, Learning
Directory's `CurriculumLookup`, and Learning Directory's bulk active
resource/instructor lookup using the caller's transaction. It stores external UUIDs
without cross-context foreign keys and never queries another context's tables.

For every daily study plan (whether student self-plan or counselor-created/replaced
student plan), every learning block catalog ID must be an active `SECTION` leaf
relevant to the target student's selectable curricula (respecting the Grade 12
retrospective study rule, which permits Grade 12 students to select across Grades 10,
11, and 12 within their assigned track). A replacement validates the entire submitted
plan against the student's selectable curricula. Owner-only favorite templates require
only active `SECTION` catalog references. Existing plans remain readable after a
curriculum change and are neither rewritten nor deleted.

Study Planning exposes the application-owned `PlannedStudyBlockLookup`. Study uses
it with the session transaction to resolve an owned `STUDY`, `REVIEW`, `VIDEO`, or
`QUESTIONS` block whose half-open window contains the proposed session start. The
result contains the authoritative catalog UUID. Study stores the block UUID
without a foreign key. Activity blocks never resolve.

Study Planning synchronously calls Study's application-owned
`StudyBlockSessionLookup` with the caller's transaction to obtain total completed
session seconds for a planned learning block. Study Planning remains authoritative
for block ownership, kind, report windows, block-end eligibility, the 90% threshold,
report persistence, and report Outbox facts.

Study Planning consumes CounselorRelations' `CounselorRelationDisconnected` domain
event with at-least-once delivery. On consumption, it lock-free deletes future
counselor-authored plans (`plan_date` strictly after the current date in
`Asia/Tehran`) prepared by that counselor for that student without publishing
additional Outbox events. Past and current-day plans remain immutable for
historical reporting.


## Daily reporting

- Reports are mutable, last-write-wins JSONB values stored on their immutable todo
  or block rows. No report revision or exclusive lock is used. A questions report
  contains independent learning and question-result facets so either workflow can
  update without replacing the other.
- Daily reporting is strictly student-only. Only the student owning the plan may
  submit reports on their own self plan (`source=SELF`) or on a plan created for them
  by an assigned counselor (`source=COUNSELOR`). Counselors and administrators cannot
  submit reports on daily study plans. The student and their currently assigned counselor
  may read them in plan detail; administrators have no implicit access. List projections
  never contain reports.
- Todo and activity reports distinguish no report from an explicit
  `completed=false`; each accepts an optional nonblank general note.
- Learning reports accept a general note and an optional incomplete reason. An
  incomplete reason is accepted only after the block ends, when no linked Study
  session is active, and completed linked-session time is below 90% of scheduled
  seconds. `OTHER` alone permits its separate optional nonblank Other note.
- Question results require nonnegative actual, wrong, and unanswered counts;
  wrong plus unanswered cannot exceed actual. Correct count is derived. Wrong and
  unanswered reasons are required exactly when their count is positive. Each
  `OTHER` reason alone permits its own separate optional Other note. A valid result,
  including actual zero, completes the question-result facet of the `QUESTIONS`
  block.
- Question outcome reasons are `CARELESSNESS`, `CONCEPTUAL_WEAKNESS`,
  `FORGETFULNESS`, `CALCULATION_PROBLEM`, `TIME_SHORTAGE`, `OPTION_HESITATION`,
  and `OTHER`. Learning incomplete reasons are `TIME_SHORTAGE`,
  `TOPIC_DIFFICULTY`, `DISTRACTION`, `FATIGUE`, `INAPPROPRIATE_PLANNING`,
  `PERSONAL_PROBLEM`, and `OTHER`.
- Todo writes are open during the target Tehran date. Activity and question-result
  writes are open during the target Tehran date only at or after the block ends
  (`at >= ends_at`). Learning report writes are open from target-date midnight until
  midnight after the following Tehran day. Reads remain available afterward.

## Events

`StudyPlanCreated`, `StudyPlanRevised`, `StudyPlanDeleted`,
`StudyPlanTodoReported`, `StudyPlanActivityBlockReported`,
`StudyPlanLearningBlockReported`, and `StudyPlanQuestionResultReported` are
schema-version-1 facts persisted to the Outbox with their transaction. Both
`SELF` and `COUNSELOR` plans emit `StudyPlanCreated`, `StudyPlanRevised`, and
`StudyPlanDeleted`. `StudyPlanCreated` and `StudyPlanRevised` include the plan's
learning-block summary payloads (`PlannedLearningBlockPayload`, excluding
`ACTIVITY` blocks), and `StudyPlanRevised` and `StudyPlanDeleted` include
`plan_date` so downstream projections remain decoupled from Study Planning
tables. Report events never contain free-form notes.
`StudyPlanQuestionResultReported` is emitted only when the plan creator differs
from the student.

## HTTP API

### Favorite study plans

Authenticated users (students, counselors, and administrators) may maintain
private, reusable favorite-plan templates. A favorite has an owner, a nonblank
name of at most 100 characters,
revision metadata, local Tehran clock values, todos, and blocks. It has no
student, target date, reports, or daily-plan cutoff. Owners can create, list,
retrieve, fully replace with an expected revision, and delete their favorites;
other accounts cannot access them. Duplicate names are allowed. Each owner is
limited by `STUDY_PLANNING__MAX_FAVORITE_PLANS` (default 20), enforced by an
atomic owner counter. Favorite changes emit `FavoriteStudyPlanCreated`,
`FavoriteStudyPlanRevised`, and `FavoriteStudyPlanDeleted` Outbox facts.

Authenticated endpoints under `/v1/study-planning` create self and assigned-
student plans, retrieve lightweight plan summaries for one or more repeated
`date` query parameters and an optional `source` query parameter (`self` or `counselor`,
default `self`), retrieve one complete plan by ID, replace a complete
plan using an expected revision, and delete a future plan. `POST /v1/study-planning/plans/self`
and `GET /v1/study-planning/plans` are student-only endpoints; counselors and administrators
receive 403 Forbidden as they do not have daily study plans for themselves. Counselors and administrators
create and list plans for their assigned students via `/v1/study-planning/students/{student_id}/plans`.
Summaries contain plan identity, source, date, and ordered block times/kinds, with activity types for
activity blocks and catalog IDs only for learning blocks; they omit todos and
other semantic block details. Plan lists queried by the student caller filter by the requested
source: `self` returns plans created by the student for itself, while `counselor`
returns plans created for the student by an assigned counselor. Counselor/admin
student-plan lists and details require both matching authorship and a current assignment;
one counselor cannot access another counselor's plans. Write requests use Tehran-local calendar and clock values;
responses expose resolved UTC `scheduled_at`, `starts_at`, and `ends_at` instants
without redundant local-clock or timezone fields. Todo and block collections are
returned in their semantic order.

The detail response nests nullable report objects on todos and blocks. Authenticated
item PUT endpoints replace todo, activity, learning, and question-result reports subject to
row-level authorship, timing, and block-completion rules.

`POST /v1/study-planning/students/future-plan-status/query` accepts 1–100
unique student IDs from a counselor or administrator and returns the configured
`future_days` plus one ordered boolean status per submitted ID. The status is true only
when the caller authored a `COUNSELOR` plan for every consecutive Gregorian date after
the request's current `Asia/Tehran` calendar date through the configured number of
future days. Today is excluded, and the rolling range may cross week, month, or year
boundaries. The positive `STUDY_PLANNING__FUTURE_PLAN_DAYS` setting controls the range
and defaults to 4. Self plans, plans authored by another counselor, and incomplete
ranges do not count. Every requested student must currently be assigned to the caller
or the entire request is forbidden.

## Read projections

- Study Planning read projections are designed for their specific response and
  retrieve only the data that response requires. Selecting a small ORM entity is
  acceptable when the response needs most of its columns and doing so materially
  simplifies typed mapping.
- A plan-detail read loads the plan root once, then todos with optional reports
  and blocks with their JSONB semantic details and optional reports. It does not
  require subtype or selection-table joins.
- Reducing query count must not duplicate plan-root data across child rows, load
  unrelated columns merely for convenience, or multiply result rows. Additional
  denormalized projections and caches require measured need and separate approval.

## Deployment

The consolidation migration defensively backfills existing normalized block rows
into JSONB and preserves Study session block references. Its downgrade reconstructs
the normalized tables before removing the consolidated fields.
