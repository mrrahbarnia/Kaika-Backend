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
7. Publishing thin transactional Outbox events upon completion (`ExamAnalysisCompleted`). Completed analyses are strictly immutable.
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
- `subject_id`: Reference to an active Learning Directory `SUBJECT` item relevant
  to the student's current curriculum.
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
  `CHAPTER`, `SECTION`, `DISCOURSE`, or `SUBTOPIC` item.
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
- **Creator-Only Draft Operations**: Only the student creator can update header info (`PATCH /v1/exam-analyses/{id}`), upsert subjects/questions, or delete the draft (`DELETE /v1/exam-analyses/{id}`).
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

### 4. COMPLETED State (Immutable)
- Represents a verified, complete dataset with an active report projection.
- Completion requires:
  - At least one subject result.
  - Strict equality for every subject:
    - `count(WRONG questions) == SubjectResult.wrong`
    - `count(UNANSWERED questions) == SubjectResult.unanswered`
    - `count(CORRECT_UNCERTAIN questions) == SubjectResult.uncertain_correct`
  - All question numbers unique and within `1 <= question_number <= total_questions`.
- **Immutability**: Once completed, an exam analysis cannot be updated or deleted (`ExamAnalysisCannotBeModified`).

### 5. FAILED State
- Background report generation or external processing encountered a failure.
- Failure details are preserved in the event delivery records.
- Allows retry of processing or reverting back to DRAFT for corrections.

## Scoring Policy

Scoring arithmetic is encapsulated behind `ExamScoringPolicy`:
- `NegativeMarkingScoringPolicy`:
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
  - `ExamAnalysisCompleted(exam_analysis_id=...)`: Emitted on `DRAFT -> COMPLETED`.
- Payload contains only `exam_analysis_id` as a thin synchronization signal.
- Consuming modules retrieve latest authoritative state in-process via `ExamAnalysisReader` / application query services.
- Exam Analysis is explicitly approved to call Identity's application-owned
  `StudentCurriculumLookup` and Learning Directory's application-owned
  `CurriculumLookup` in the caller's transaction. It receives UUIDs and relevant
  catalog records only, stores no cross-context foreign keys, and never reads either
  module's tables directly.
- Curriculum changes do not alter completed analyses. Completed analyses and their
  report projections remain immutable and readable without a historical curriculum
  snapshot.
