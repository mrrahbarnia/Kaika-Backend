# Study Planning Bounded Context

## Status

Approved domain specification for the Study Planning bounded context.

## Responsibility

Study Planning owns a student's daily plans, their wake/sleep window, scheduled
blocks, authorship, and pre-day revision lifecycle. It does not own users,
counselor assignments, the Learning Directory, study rooms, or study sessions.

## Model and invariants

- A student may have one `SELF` and one `COUNSELOR` plan per Tehran calendar date.
- Only an Identity `USER` creates a self plan. Only the currently assigned
  counselor creates a counselor plan.
- A plan can be created, replaced, or hard-deleted only before 00:00
  `Asia/Tehran` on its target date. Only its creator may replace or delete it.
- Wake and sleep are different minute-aligned clock values. A sleep clock earlier
  than wake occurs on the following date.
- Positive minute-aligned blocks cover the whole awake interval exactly. They do
  not overlap or leave gaps; REST is submitted explicitly.
- Activity blocks use `SCHOOL`, `CLASS`, `MEAL`, `REST`, or `OTHER` and contain no
  study classification. Study blocks require an active Learning Directory catalog ID and a
  method: `STUDY`, `REVIEW`, `VIDEO`, or `QUESTIONS`.
- An `OTHER` activity may carry a non-blank free-form note describing the
  activity. Other activity types do not accept a note.
- Activity and study blocks are separate domain types. Persistence gives every
  block one shared timeline identity in `study_plan_blocks`, with its semantic
  fields stored one-to-one in either `study_plan_activity_blocks` or
  `study_plan_study_blocks`.
- `STUDY` and `REVIEW` require one of `TEXTBOOK`,
  `SUPPLEMENTARY_BOOK_LESSON`, or `CLASS_NOTES`. `QUESTIONS` requires
  `MULTIPLE_CHOICE` or `DESCRIPTIVE`. `VIDEO` has no subtype.
- Replacements are full aggregate replacements guarded by an expected revision.
  Past/current-day plans and blocks remain immutable for later reporting.

## Cross-module contracts

Study Planning synchronously calls CounselorRelations' application-owned
`CounselorAssignmentLookup` and Learning Directory's application-owned bulk active
item lookup using the caller's transaction. It stores external UUIDs without
cross-context foreign keys.

Study Planning exposes the application-owned `PlannedStudyBlockLookup`. Study uses
it with the session transaction to resolve an owned STUDY block whose half-open
window contains the proposed session start. The result contains the authoritative
catalog UUID. Study stores the block UUID without a foreign key.

## Events

`StudyPlanCreated`, `StudyPlanRevised`, and `StudyPlanDeleted` are schema-version-1
facts persisted to the Outbox with the aggregate transaction.

## HTTP API

Authenticated endpoints under `/v1/study-planning` create self and counselor
plans, retrieve the plans for a date or one plan, replace a complete plan using an
expected revision, and delete a future plan. Students can read both of their plans;
their currently assigned counselor can also read both. Administrators have no
implicit access.

Reports, completion checkboxes, and report notes are intentionally deferred.
