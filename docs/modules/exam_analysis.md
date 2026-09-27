# Exam Analysis Bounded Context

## Status

Approved domain specification for the Exam Analysis bounded context.

## Responsibility and Ownership

The `exam_analysis` module owns a student's **retrospective analysis of an exam** rather than the administrative definition or contents of the exam itself. Its primary responsibilities include:

1. Lifecycle management of resumable exam analysis drafts.
2. Incremental recording of subject-level results and detailed question-level error analyses.
3. Strict enforcement of draft vs. completed domain validity invariants.
4. Replaceable domain scoring policies (including negative marking).
5. Generation of deterministic whole-exam and subject-level error/topic distribution reports.
6. Maintenance of an optimized, atomic completed report read projection (`exam_analysis_reports`).
7. Publishing thin transactional Outbox events upon completion (`ExamAnalysisCompleted`) and subsequent corrections (`ExamAnalysisUpdated`).
8. Supporting post-completion corrections that preserve completed invariants and regenerate projections atomically.

## Domain Model and Terminology

### Aggregate Root: `ExamAnalysis`

- `id`: Unique domain identifier (`ExamAnalysisId`).
- `student_id`: Owning student user identifier (`UserId`).
- `title`: Non-empty, trimmed title (e.g., "آزمون آزمایشی ۳ مهر").
- `exam_date`: Date the exam was taken. Must not be in the future (relative to UTC).
- `status`: Lifecycle state (`DRAFT` or `COMPLETED`).
- `version`: Monotonically increasing aggregate revision used for optimistic concurrency control.
- `completed_at`: UTC timestamp of completion; `None` while in draft.
- `created_at` / `updated_at`: UTC tracking timestamps.
- `subjects`: Map of `SubjectId` to `SubjectResult` child entities.

### Child Entity: `SubjectResult`

- `id`: Unique identifier (`SubjectResultId`).
- `exam_analysis_id`: Owning aggregate identifier.
- `subject_id`: Reference to a Learning Catalog subject item.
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
- `topic_id`: Reference to a Learning Catalog topic item.
- `response_status`: One of `WRONG`, `UNANSWERED`, `CORRECT_UNCERTAIN`. Confidently correct questions are not analyzed.
- `reason`: Specific error cause categorized under `KNOWLEDGE`, `SKILL`, or `PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL`.
- `solution_understanding`: Post-review comprehension state (`SELF_UNDERSTOOD`, `UNDERSTOOD_WITH_SOLUTION`, `STILL_NOT_UNDERSTOOD`).

## Lifecycle and Invariants

### 1. DRAFT State
- Allows partial entries so students can leave and resume analysis.
- Maximum count invariants:
  - `count(WRONG questions) <= SubjectResult.wrong`
  - `count(UNANSWERED questions) <= SubjectResult.unanswered`
  - `count(CORRECT_UNCERTAIN questions) <= SubjectResult.uncertain_correct`

### 2. COMPLETED State
- Represents a verified, complete dataset with an active report projection.
- Completion requires:
  - At least one subject result.
  - Strict equality for every subject:
    - `count(WRONG questions) == SubjectResult.wrong`
    - `count(UNANSWERED questions) == SubjectResult.unanswered`
    - `count(CORRECT_UNCERTAIN questions) == SubjectResult.uncertain_correct`
  - All question numbers unique and within `1 <= question_number <= total_questions`.

### 3. Corrections After Completion
- Completed analyses remain editable provided any mutation preserves all completion invariants.
- If a proposed mutation would violate count equality or constraints, it is rejected and rolled back.
- If valid, the aggregate version increments, report projection is rebuilt, and `ExamAnalysisUpdated` is emitted atomically in the same transaction.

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
  - `ExamAnalysisCompleted(exam_analysis_id=...)`: Emitted only on `DRAFT -> COMPLETED`.
  - `ExamAnalysisUpdated(exam_analysis_id=...)`: Emitted on valid post-completion updates.
- Payload contains only `exam_analysis_id` as a thin synchronization signal.
- Consuming modules retrieve latest authoritative state in-process via `ExamAnalysisReader` / application query services.
