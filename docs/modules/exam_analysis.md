# Exam Analysis Bounded Context

## Status

Approved domain specification for the Exam Analysis bounded context.

## Responsibility and Ownership

The `exam_analysis` module owns a student's **retrospective analysis of an exam** rather than the administrative definition or contents of the exam itself. Its primary responsibilities include:

1. Lifecycle management of resumable exam analysis drafts.
2. Incremental recording of subject-level results and detailed question-level error analyses.
3. Strict enforcement of single active draft per student and draft-only updates and deletion by the student creator.
4. Replaceable domain scoring policies (including negative marking).
5. Generation of deterministic whole-exam and subject-level error/topic distribution reports upon completion.
6. Maintenance of an optimized, atomic completed report read projection (`exam_analysis_reports`).
7. Publishing thin transactional Outbox events upon completion
   (`ExamAnalysisCompleted`) and the first counselor report read
   (`ExamAnalysisReadByCounselor`). Completed analysis content is immutable.
8. Dynamic period windows and quota enforcement managed by platform administrators.

## Domain Model and Terminology

### Aggregate Root: `ExamAnalysis`

- `id`: Unique domain identifier (`ExamAnalysisId`).
- `student_id`: Owning student user identifier (`UserId`).
- `title`: Non-empty, trimmed title (e.g., "آزمون آزمایشی ۳ مهر").
- `exam_date`: Date the exam was taken. Must not be in the future (relative to UTC).
- `status`: Lifecycle state (`DRAFT`, `PROCESSING`, `COMPLETED`, or `FAILED`).
- `version`: Monotonically increasing aggregate revision used for optimistic concurrency control.
- `completed_at`: UTC timestamp of completion; `None` while not completed.
- `counselor_read_at`: UTC timestamp of the first successful report read by an
  assigned counselor or administrator; `None` until that read occurs.
- `created_at` / `updated_at`: UTC tracking timestamps.
- `subjects`: Map of `SubjectId` to `SubjectResult` child entities.

### Entity: `PeriodWindow`

- `id`: Unique domain identifier (`PeriodWindowId`).
- `start_date`: Start date of the period window (inclusive).
- `end_date`: End date of the period window (inclusive, `start_date <= end_date`).
- `max_exams`: Maximum number of exams a student may create in this window (`max_exams > 0`).
- `created_at` / `updated_at`: UTC tracking timestamps.
- Invariants: Period windows must not overlap with existing windows (`start_date <= other.end_date AND end_date >= other.start_date`).

### Child Entity: `SubjectResult`

- `id`: Unique identifier (`SubjectResultId`).
- `exam_analysis_id`: Owning aggregate identifier.
- `subject_id`: Reference to an active Learning Directory `COURSE` item relevant
  to the student's selectable curricula (respecting the Grade 12 retrospective study rule,
  which permits Grade 12 students to select courses across Grades 10, 11, and 12 in their track).
- `total_questions`: Total questions in this subject (`total_questions > 0`).
- `correct`: Confidently correct count (`>= 0`).
- `wrong`: Incorrect answer count (`>= 0`).
- `unanswered`: Omitted question count (`>= 0`).
- `uncertain_correct`: Sub-count of correct questions where the student was unsure (`0 <= uncertain_correct <= correct`).
- Invariant: `correct + wrong + unanswered == total_questions`.

### Child Entity: `QuestionAnalysis`

- `id`: Unique identifier (`QuestionAnalysisId`).
- `exam_subject_result_id`: Owning subject result identifier.
- `question_number`: 1-based index (`1 <= question_number <= total_questions`). Unique per subject.
- `topic_id`: Reference to an active, curriculum-relevant Learning Directory
  `SECTION` item whose ancestor course strictly matches `SubjectResult.subject_id`.
- `response_status`: One of `WRONG`, `UNANSWERED`, `CORRECT_UNCERTAIN`. Confidently correct questions are not analyzed.
- `reason`: Specific error cause categorized under `KNOWLEDGE`, `SKILL`, or `PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL`.
- `solution_understanding`: Post-review comprehension state (`SELF_UNDERSTOOD`, `UNDERSTOOD_WITH_SOLUTION`, `STILL_NOT_UNDERSTOOD`).

## Lifecycle and Invariants

### 1. DRAFT State
- Allows partial entries so students can leave and resume analysis.
- Every subject and question-topic mutation is validated against the actor's current
  curriculum. Completion validates the complete draft again, so changing curriculum
  while a draft is open can make old selections ineligible until corrected.
- **Single Active Draft**: A student can have at most one active `DRAFT` at any given time. Creating a second draft is rejected (`ExamAnalysisDraftAlreadyExists`) and guarded at the DB level by a partial unique index (`uq_exam_analyses_student_draft`).
- **Creator-Only Draft Operations**: Only the student creator can update header info (`PATCH /v1/exam-analyses/{id}`), upsert or delete subjects, upsert questions, or delete the draft (`DELETE /v1/exam-analyses/{id}`).
- **Subject Deletion**: `DELETE /v1/exam-analyses/{id}/subjects/{subject_id}?version=N`
  hard deletes an existing subject result and its question analyses from a draft.
  It requires the current aggregate version, increments that version on success,
  and permits deleting the final subject because drafts may be incomplete.
- **Draft Deletion**: Hard deletes the draft exam row and child records, releasing the quota slot and draft lock.
- Maximum count invariants:
  - `count(WRONG questions) <= SubjectResult.wrong`
  - `count(UNANSWERED questions) <= SubjectResult.unanswered`
  - `count(CORRECT_UNCERTAIN questions) <= SubjectResult.uncertain_correct`

### 2. Period Quota Enforcement
- Admin users create and delete period windows (`POST/GET/DELETE /v1/exam-analyses/windows`).
- Windows must be strictly non-overlapping.
- When creating a draft or updating `exam_date`, the system finds the window where `window.start_date <= exam_date <= window.end_date`.
- If no window covers `exam_date`, creation/update is rejected (`ExamAnalysisWindowNotFound`).
- If total exams taken by the student within `[window.start_date, window.end_date]` has reached `window.max_exams`, the request is rejected (`ExamAnalysisQuotaExceeded`).

### 3. PROCESSING State
- Aggregate is undergoing background data aggregation and report generation (e.g., external LLM calls).
- State mutations are locked during processing.

### 4. COMPLETED State (Content Immutable)
- Represents a verified, complete dataset with an active report projection.
- Completion requires:
  - At least one subject result.
  - Strict equality for every subject:
    - `count(WRONG questions) == SubjectResult.wrong`
    - `count(UNANSWERED questions) == SubjectResult.unanswered`
    - `count(CORRECT_UNCERTAIN questions) == SubjectResult.uncertain_correct`
  - All question numbers unique and within `1 <= question_number <= total_questions`.
- **Content immutability**: Once completed, exam content cannot be updated or deleted
  (`ExamAnalysisCannotBeModified`). The sole permitted state transition is setting
  `counselor_read_at` once through `mark_read_by_counselor`; it does not change the
  aggregate version or ordinary `updated_at`.

### 5. FAILED State
- Background report generation or external processing encountered a failure.
- Failure details are preserved in the event delivery records.
- Allows retry of processing or reverting back to DRAFT for corrections.

## Scoring Policy

Scoring arithmetic is encapsulated in `NegativeMarkingScoringPolicy`:
- `adjusted_score = correct - (wrong * penalty)` where default `penalty = 1/3`.
- `percentage = (adjusted_score / total_questions) * 100`.
- `CORRECT_UNCERTAIN` is already included in `correct` and receives full positive value.
- `unanswered` questions have zero penalty.
- Calculations utilize `Decimal` precision, rounded to two decimal places at presentation boundaries.

## Read Projection (`exam_analysis_reports`)

To provide ultra-fast reads without repeated joins, groupings, and scoring recalculations, completed analyses maintain a denormalized read projection:
- `exam_analysis_id`: Primary key.
- `student_id`: Indexed for student filtering.
- `exam_date`: Exam date.
- `report_data`: JSONB containing subject-level and exam-level percentage, counts, and reason/topic distributions.

## Outbox and Cross-Module Integration

- Events:
  - `ExamAnalysisCompleted(exam_analysis_id=..., student_id=..., exam_title=..., exam_date=...)`: Emitted on `DRAFT -> COMPLETED`.
  - `ExamAnalysisReadByCounselor(exam_analysis_id=...)`: Emitted only when
    `counselor_read_at` changes from `None` on the first assigned counselor/admin
    report read.
- `ExamAnalysisCompleted` carries the analysis ID and the owning student ID; consuming
  modules retrieve additional authoritative state in-process via `ExamAnalysisReader` / application query services.
- Exam Analysis is explicitly approved to call Identity's application-owned
  `StudentCurriculumLookup` and Learning Directory's application-owned
  `CurriculumLookup` in the caller's transaction. It receives UUIDs and relevant
  catalog records only, stores no cross-context foreign keys, and never reads either
  module's tables directly.
- Exam Analysis is explicitly approved to call CounselorRelations'
  application-owned `CounselorAssignmentLookup` in the caller's transaction when
  authorizing completed-report reads, completed-analysis list reads, and completed
  exam comparisons. The owning student may list all of their analyses, read their
  reports, and compare their completed analyses; counselors and administrators may
  list completed analyses, read reports, or compare completed analyses only while
  currently assigned to that student.
- Curriculum changes do not alter completed analyses. Completed analyses and their
  report projections remain immutable and readable without a historical curriculum
  snapshot.

## Exam Analysis List Reads

- `GET /v1/exam-analyses` lists the authenticated student's analyses in
  `(exam_date DESC, id DESC)` order. It supports an optional lifecycle status and
  up to 12 inclusive exam-date ranges with cursor pagination. Ranges are supplied
  by repeating `period=YYYY-MM-DD,YYYY-MM-DD`; an analysis is included when its
  exam date belongs to any supplied range.
- Student-facing lifecycle statuses are limited to `DRAFT`, `PROCESSING`, and
  `COMPLETED`. The internal `FAILED` state is represented as `PROCESSING` in all
  student responses. Filtering by `PROCESSING` includes analyses whose internal
  state is either `PROCESSING` or `FAILED`; `FAILED` is not an accepted public
  filter value.
- `GET /v1/exam-analyses/students/{student_id}` lists only `COMPLETED` analyses for
  a student currently assigned to the calling counselor or administrator. It
  supports the same repeated date ranges and cursor pagination but no
  caller-selected lifecycle status. It supports an optional `read_filter` query
  parameter accepting `all`, `read`, `unread`, or `unassigned` (defaulting to `all`).
  When omitted or set to `all`, completed exams across all read statuses are returned.
- Student list items contain only the analysis ID, title, lifecycle status, and exam
  date. Assigned-student list items also contain `read_status`, which reports
  `READ` (report retrieved by an assigned counselor), `UNREAD` (completed during
  the calling counselor's assignment and unread), or `UNASSIGNED` (completed prior to
  the calling counselor's assignment and unread).

## Counselor Report Read State

- `counselor_read_at` is a one-way, nullable aggregate timestamp. Completed exam
  content remains immutable, while this domain-owned interaction state may change
  once from `None` to the UTC time of the first successful report read by the
  currently assigned counselor or administrator.
- The first transition records `ExamAnalysisReadByCounselor` with only the analysis
  ID and persists it through the transactional Outbox. Student reads, denied reads,
  failed reads, and later counselor reads do not change the timestamp or emit the
  event.
- Read state remains set after counselor reassignment. When a newly assigned counselor
  views completed exams, unread exams completed prior to their assignment timestamp
  (`completed_at < assigned_at`) are reported with `read_status: UNASSIGNED`. Reading
  an `UNASSIGNED` exam report sets `counselor_read_at` and transitions it to `READ`.
  Filtering by counselor read status is supported via `read_filter` (`all`, `read`,
  `unread`, `unassigned`) on the student list endpoint. Notification consumption of the event
  is outside the current scope.
- `POST /v1/exam-analyses/students/unread-status/query` accepts 1–100 unique
  student IDs and returns one ordered boolean status per submitted ID. A status is
  true when that student has at least one `COMPLETED` analysis whose
  `counselor_read_at` is null and which was completed during the calling counselor's
  assignment (`completed_at >= assigned_at`). Draft, processing, failed, and pre-assignment
  analyses do not count toward this unread status.
  The batch read never marks reports read or emits events. Every requested student
  must currently be assigned to the counselor or administrator caller, otherwise
  the entire request is forbidden.

## Subject Question Detail Reads

- `GET /v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}` returns one
  subject result and its question analyses ordered by question number without
  loading unrelated subjects.
- The owning student may read this detail while the analysis is `DRAFT`,
  `PROCESSING`, `COMPLETED`, or `FAILED`.
- A counselor or administrator may read it only when the analysis is `COMPLETED`
  and they are currently assigned to the owning student.
- A staff subject-detail read does not set `counselor_read_at` and does not emit
  `ExamAnalysisReadByCounselor`; only the completed-report endpoint has that
  interaction side effect.

## Completed Exam Comparisons

- `POST /v1/exam-analyses/comparison` compares between two and five distinct
  completed analyses belonging to one student.
- The caller selects at least two distinct subjects. Every selected subject must
  be present in every selected analysis; subjects outside that intersection are
  rejected.
- Students may compare only their own analyses. Counselors and administrators may
  compare analyses only for a student currently assigned to them.
- Results are series-oriented for chart rendering. Exams are ordered by
  `(exam_date ASC, id ASC)`, subject series preserve request order, and each point
  contains the exam analysis ID and stored completed-report percentage.
- The response exposes subject identifiers rather than current Learning Directory
  display names. Clients resolve display names from their Learning Directory data.
