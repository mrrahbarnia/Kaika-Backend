# Exam Analysis Bounded Context

## Status

Approved domain specification for the Exam Analysis bounded context.

## Responsibility and Ownership

The `exam_analysis` module owns:
1. Platform-administrator management of exam seasons (`ExamSeason`, e.g., `سال تحصیلی ۱۴۰۵-۱۴۰۶` and `تابستان ۱۴۰۶`) with a database-enforced single active season (`is_active`) and yearly/seasonal national mock exam schedules (`ScheduledExam`) for **Maze (`ماز`)** and **Ghalamchi (`قلم‌چی`)**, scoped by `(provider, curriculum_id, exam_date)`, defining each exam's fixed subjects, fixed `total_questions` per subject, booklet `display_order`, and allowed Learning Directory `SECTION`s.
2. Student discovery of eligible scheduled exam dates (automatically scoped to the currently active `ExamSeason`, filtered by selected provider, the student's active curriculum, `exam_date <= today` in `Asia/Tehran`, and excluding exams the student already started or completed) and scheduled exam details (subjects, `total_questions`, and allowed sections).
3. Lifecycle management of resumable exam analysis drafts bound to a specific `ScheduledExam`.
4. Strict enforcement of single active draft per student (`uq_exam_analyses_student_draft`), at most one analysis per `(student_id, scheduled_exam_id)` (`uq_exam_analyses_student_scheduled_exam`), and creator-only draft updates and deletion.
5. Replaceable domain scoring policies (including negative marking).
6. Generation of deterministic whole-exam and subject-level error/section distribution reports upon completion.
7. Maintenance of a normalized, atomic completed report read projection (`exam_analysis_reports`).
8. Publishing transactional Outbox events upon completion (`ExamAnalysisCompleted`) and counselor read state tracking (`counselor_read_at`). Completed analysis content is immutable.

## Domain Model and Terminology

### Aggregate Root: `ExamSeason`

- `id`: Unique domain identifier (`ExamSeasonId`).
- `kind`: Season kind (`ExamSeasonKind`: `ACADEMIC_YEAR` or `SUMMER`).
- `jalali_year`: Jalali year (`SMALLINT`, `1400 <= jalali_year <= 1500`).
- `title`: Derived deterministically in the domain from `(kind, jalali_year)` (e.g., `"سال تحصیلی ۱۴۰۵-۱۴۰۶"` for `ACADEMIC_YEAR` + `1405`, `"تابستان ۱۴۰۶"` for `SUMMER` + `1406`); not stored redundantly in PostgreSQL.
- `is_active`: Boolean flag controlling which season is currently visible and selectable for student exam analyses.
- `created_at` / `updated_at`: UTC tracking timestamps.
- **Uniqueness**: Unique `(kind, jalali_year)` (`uq_exam_seasons_kind_jalali_year`).
- **Single Active Season**: At most one row may have `is_active = TRUE`, enforced by a PostgreSQL partial unique index (`uq_exam_seasons_single_active`). Switching active seasons is performed atomically via `activate`, never leaving readers observing zero active seasons.
- **Deletion**: Only inactive seasons with no referencing `ScheduledExam` rows (`ON DELETE RESTRICT`) may be deleted.

### Aggregate Root: `ScheduledExam`

- `id`: Unique domain identifier (`ScheduledExamId`).
- `provider`: Exam provider (`ExamProvider`: `MAZE` or `GHALAMCHI`).
- `curriculum_id`: Reference to a selectable Learning Directory curriculum (`CurriculumId`, combining grade and academic track).
- `exam_season_id`: Foreign key to `exam_seasons.id` (`ExamSeasonId`, `ON DELETE RESTRICT`).
- `exam_date`: Calendar date of the exam.
- `title`: Derived deterministically in the domain from `(provider, exam_date)` in the Jalali calendar (e.g., `"ماز ۱۷ مهر"`, `"قلم‌چی ۱۹ مهر"`); not stored redundantly in PostgreSQL.
- `subjects`: Non-empty tuple of `ScheduledExamSubject` child entities with unique `subject_id` and unique non-negative `display_order`, sorted by `display_order`.
- `created_at` / `updated_at`: UTC tracking timestamps.
- **Uniqueness**: Unique `(provider, curriculum_id, exam_date)` enforced in PostgreSQL (`uq_scheduled_exams_provider_curriculum_date`).
- **Immutability**: Admins may create scheduled exams for any date (allowing mid-year schedule loading), but may update or delete a scheduled exam only when `exam_date > today` (`Asia/Tehran`) **and** no student `ExamAnalysis` references it (backed by `ON DELETE RESTRICT` foreign keys).

#### Child Entity: `ScheduledExamSubject`

- `id`: Unique identifier (`ScheduledExamSubjectId`).
- `scheduled_exam_id`: Owning `ScheduledExamId`.
- `subject_id`: Logical reference to an active Learning Directory `SUBJECT` (`SubjectId`) reachable in the exam's selectable curricula.
- `total_questions`: Fixed positive integer (`total_questions > 0`).
- `display_order`: Non-negative integer ordering subjects as they appear in the exam booklet.
- `sections`: Non-empty tuple of `ScheduledExamSubjectSection` items with unique `section_id`s.

#### Child Entity: `ScheduledExamSubjectSection`

- `id`: Unique identifier (`ScheduledExamSubjectSectionId`).
- `scheduled_exam_subject_id`: Owning `ScheduledExamSubjectId`.
- `section_id`: Logical reference to an active Learning Directory `SECTION` (`SectionId`) belonging to the parent `subject_id` and eligible for the exam's curriculum (Grades 10–11 own grade only; Grade 12 Grades 10–12 in the same track).

### Aggregate Root: `ExamAnalysis`

- `id`: Unique domain identifier (`ExamAnalysisId`).
- `student_id`: Owning student user identifier (`UserId`).
- `scheduled_exam_id`: Reference to the owning `ScheduledExamId` (`ON DELETE RESTRICT`).
- `provider` / `exam_date` / derived `title`: Hydrated from `scheduled_exams` (never duplicated on `exam_analyses`).
- `status`: Lifecycle state (`DRAFT`, `PROCESSING`, `COMPLETED`, or `FAILED`).
- `version`: Monotonically increasing aggregate revision used for optimistic concurrency control.
- `completed_at`: UTC timestamp of completion; `None` while not completed.
- `counselor_read_at`: UTC timestamp of the first successful report read by an assigned counselor or administrator; `None` until that read occurs.
- `created_at` / `updated_at`: UTC tracking timestamps.
- `subjects`: Map of `SubjectId` to `SubjectResult` child entities.

### Child Entity: `SubjectResult`

- `id`: Unique identifier (`SubjectResultId`).
- `exam_analysis_id`: Owning aggregate identifier.
- `scheduled_exam_subject_id`: Reference to `ScheduledExamSubjectId` (`ON DELETE RESTRICT`), resolving `subject_id`.
- `subject_id`: Resolved `SubjectId` from `scheduled_exam_subjects`.
- `total_questions`: Fixed from `ScheduledExamSubject.total_questions` (persisted on `exam_subject_results` to keep PostgreSQL's `correct + wrong + unanswered = total_questions` CHECK constraint enforced).
- `correct`: Confidently correct + uncertain correct total (`>= 0`).
- `wrong`: Incorrect answer count (`>= 0`).
- `unanswered`: Omitted question count (`>= 0`).
- `uncertain_correct`: Sub-count of `correct` questions where the student was unsure (`0 <= uncertain_correct <= correct`).
- Invariant: `correct + wrong + unanswered == total_questions`.

### Child Entity: `QuestionAnalysis`

- `id`: Unique identifier (`QuestionAnalysisId`).
- `exam_subject_result_id`: Owning subject result identifier.
- `scheduled_exam_subject_section_id`: Reference to `ScheduledExamSubjectSectionId` (`ON DELETE RESTRICT`), resolving `section_id`.
- `section_id`: Resolved `SectionId` from `scheduled_exam_subject_sections`, strictly restricted to the sections configured for this scheduled exam subject.
- `question_number`: 1-based index (`1 <= question_number <= total_questions`). Unique per subject.
- `response_status`: One of `WRONG`, `UNANSWERED`, `CORRECT_UNCERTAIN`. Confidently correct questions are not analyzed.
- `reason`: Specific error cause categorized under `KNOWLEDGE`, `SKILL`, or `PHYSICAL_PSYCHOLOGICAL_ENVIRONMENTAL`.
- `solution_understanding`: Post-review comprehension state (`SELF_UNDERSTOOD`, `UNDERSTOOD_WITH_SOLUTION`, `STILL_NOT_UNDERSTOOD`).

## Lifecycle and Invariants

### 1. Scheduled Exam Eligibility & Quota
- A student may create a draft only for a `ScheduledExam` belonging to the currently active `ExamSeason` (`is_active = TRUE`), whose `curriculum_id` matches the student's active curriculum, and whose `exam_date <= today` (`Asia/Tehran`).
- **One Analysis Per Scheduled Exam**: Enforced by `UNIQUE (student_id, scheduled_exam_id)` (`uq_exam_analyses_student_scheduled_exam`). Deleting a draft releases that scheduled exam so the student may start it again; once completed, it cannot be retaken.
- **Single Active Draft**: A student can have at most one active `DRAFT` at any given time (`uq_exam_analyses_student_draft`).
- Draft headers are bound to their `ScheduledExam` and cannot be mutated (no `PATCH /v1/exam-analyses/{id}`).

### 2. DRAFT State
- Allows partial entries so students can leave and resume analysis.
- **Subset Participation**: Students may analyze any non-empty subset (`>= 1`) of the scheduled exam's configured subjects, while strictly restricting chosen subjects and question sections to that scheduled exam's configured subjects and sections.
- **Derived `total_questions`**: `PUT /v1/exam-analyses/{id}/subjects/{subject_id}` derives `total_questions` from `scheduled_exam_subjects`; students submit only `correct`, `wrong`, `unanswered`, `uncertain_correct`, and `version`.
- **Creator-Only Draft Operations**: Only the student creator can upsert/delete subjects, batch-upsert questions, complete, or delete the draft.
- **Subject Deletion**: `DELETE /v1/exam-analyses/{id}/subjects/{subject_id}?version=N` hard-deletes a subject result and its question analyses from a draft, incrementing the version.
- **Draft Deletion**: Hard-deletes the draft row and child records, releasing both the active-draft lock and the `(student_id, scheduled_exam_id)` slot.
- Draft maximum count invariants:
  - `count(WRONG questions) <= SubjectResult.wrong`
  - `count(UNANSWERED questions) <= SubjectResult.unanswered`
  - `count(CORRECT_UNCERTAIN questions) <= SubjectResult.uncertain_correct`

### 3. COMPLETED State (Content Immutable)
- Completion requires:
  - At least one subject result (`>= 1` subject from the scheduled exam).
  - Strict equality for every recorded subject:
    - `count(WRONG questions) == SubjectResult.wrong`
    - `count(UNANSWERED questions) == SubjectResult.unanswered`
    - `count(CORRECT_UNCERTAIN questions) == SubjectResult.uncertain_correct`
  - All question numbers unique and within `1 <= question_number <= total_questions`.
- **Content immutability**: Once completed, exam content cannot be updated or deleted (`ExamAnalysisCannotBeModified`). The sole permitted state transition is setting `counselor_read_at` once on the first assigned counselor/admin report read.

## Scoring Policy

Scoring arithmetic is encapsulated in `NegativeMarkingScoringPolicy`:
- `adjusted_score = correct - (wrong * penalty)` where default `penalty = 1/3`.
- `percentage = (adjusted_score / total_questions) * 100`.
- `CORRECT_UNCERTAIN` is already included in `correct` and receives full positive value.
- `unanswered` questions have zero penalty.
- Calculations utilize `Decimal` precision, rounded to two decimal places at presentation boundaries.

## Read Projection (`exam_analysis_reports`)

Completed analyses maintain a lean denormalized read projection joined by PK with `exam_analyses` and `scheduled_exams`:
- `exam_analysis_id`: Primary key (`FK -> exam_analyses.id ON DELETE CASCADE`).
- `report_data`: JSONB containing `provider`, derived `title`, exam-level `summary`, per-subject percentages/counts, and `reason_distribution`, `category_distribution`, and `section_distribution` (plus `most_frequent_reason` and `most_frequent_section_id` per subject).
- `created_at` / `updated_at`: UTC tracking timestamps.

## Outbox and Cross-Module Integration

- Events:
  - `ExamAnalysisCompleted(exam_analysis_id=..., student_id=..., scheduled_exam_id=..., provider=..., curriculum_id=..., exam_season_id=..., exam_title=..., exam_date=..., subjects=...)`: Emitted on `DRAFT -> COMPLETED` (all header fields strictly non-null). Each `ExamSubjectScorePayload` carries `tested_section_ids: tuple[SectionId, ...]` (all configured sections on that `ScheduledExamSubject`, including 0-error sections) and `sections: tuple[ExamSectionReasonsPayload, ...]` keyed by `section_id`, where each section payload includes both `reasons_count` and `solution_understanding_counts` across all `SolutionUnderstanding` values (`SELF_UNDERSTOOD`, `UNDERSTOOD_WITH_SOLUTION`, `STILL_NOT_UNDERSTOOD`).
  - `ExamAnalysisReadByCounselor(exam_analysis_id=...)`: Defined for first counselor report read notifications.
- Public Application Contract (`ScheduledExamScheduleLookup`):
  - Exam Analysis exposes an explicitly approved narrow read-only `ScheduledExamScheduleLookup` Protocol (implemented by `PostgresScheduledExamScheduleLookup`) returning `UpcomingScheduledExamSyllabus` records using stdlib/UUID primitives only (`scheduled_exam_id`, `provider`, `curriculum_id`, `exam_season_id`, `exam_date`, `title`, `subject_sections`).
  - `get_recent_scheduled_exam_ids_per_provider(session, *, curriculum_id, exam_season_id, up_to_date, limit_per_provider)` returns up to `limit_per_provider` most recent scheduled exam IDs per provider with `exam_date <= up_to_date` (ranked by `exam_date DESC, id DESC`) so `insight` can infer active providers by missed scheduled exams rather than calendar days.
  - `get_next_scheduled_exams(session, *, curriculum_id, exam_season_id, providers, after_date)` returns at most one next upcoming `ScheduledExam` per requested provider (`DISTINCT ON (provider)` ordered by `exam_date ASC`) so `insight` can determine repeating sections and trigger proactive backlog wake-ups without reading `exam_analysis` tables directly.
- Exam Analysis is explicitly approved to call:
  - Identity's `StudentCurriculumLookup` (to resolve the student's active curriculum when listing available scheduled exams, reading scheduled exam details, and creating a draft).
  - Learning Directory's `CurriculumLookup` (`is_selectable` and `validate_subject_sections` when administrators create or update scheduled exams).
  - CounselorRelations' `CounselorAssignmentLookup` (when authorizing counselor/admin reads, unread-status checks, and comparisons).
- Stores no cross-context foreign keys and never queries another context's tables directly.

## HTTP API

### Admin Exam Season Endpoints
- `POST /v1/exam-analyses/admin/exam-seasons` (`201`): Create an exam season (`kind`, `jalali_year`, optional `is_active`; when `true`, atomically deactivates any previously active season).
- `GET /v1/exam-analyses/admin/exam-seasons` (`200`): List all exam seasons ordered by `is_active DESC, jalali_year DESC, kind ASC`.
- `POST /v1/exam-analyses/admin/exam-seasons/{exam_season_id}/activate` (`200`): Atomically activate the target exam season.
- `DELETE /v1/exam-analyses/admin/exam-seasons/{exam_season_id}` (`200`): Delete an inactive, unreferenced exam season.

### Admin Scheduled Exam Endpoints
- `POST /v1/exam-analyses/admin/scheduled-exams` (`201`): Create a scheduled exam bound to an `exam_season_id` with its subjects, fixed `total_questions`, `display_order`, and allowed `section_ids`.
- `GET /v1/exam-analyses/admin/scheduled-exams` (`200`): Cursor-paginated list of scheduled exams with optional `provider`, `curriculum_id`, and `exam_season_id` filters.
- `PUT /v1/exam-analyses/admin/scheduled-exams/{scheduled_exam_id}` (`200`): Replace a strictly future (`exam_date > today`), unreferenced scheduled exam.
- `DELETE /v1/exam-analyses/admin/scheduled-exams/{scheduled_exam_id}` (`200`): Delete a strictly future (`exam_date > today`), unreferenced scheduled exam.

### Scheduled Exam Discovery Endpoints
- `GET /v1/exam-analyses/scheduled-exams?provider=maze|ghalamchi` (`200`): Student dropdown endpoint returning lightweight available scheduled exams (`id`, `provider`, `exam_season_id`, `exam_season_title`, `exam_date`, `title`) from the currently active `ExamSeason` for the student's active curriculum where `exam_date <= today` (`Asia/Tehran`) and the student has no existing analysis.
- `GET /v1/exam-analyses/scheduled-exams/{scheduled_exam_id}` (`200`): Full scheduled exam detail including subjects, fixed `total_questions`, `display_order`, and allowed `section_ids` (accessible by admins, counselors, and students for their curriculum or existing analyses).

### Exam Analysis Endpoints
- `POST /v1/exam-analyses` (`201`): Create a draft for `{ "scheduled_exam_id": UUID }`.
- `GET /v1/exam-analyses` (`200`): List the authenticated student's analyses in `(exam_date DESC, id DESC)` order with optional `status`, repeated `period=YYYY-MM-DD,YYYY-MM-DD`, and cursor pagination.
- `GET /v1/exam-analyses/students/{student_id}` (`200`): List `COMPLETED` analyses for an assigned student with `read_filter` (`all`, `read`, `unread`, `unassigned`), repeated `period`, and cursor pagination.
- `POST /v1/exam-analyses/students/unread-status/query` (`200`): Batch query unread status for 1–100 assigned students.
- `GET /v1/exam-analyses/{exam_analysis_id}` (`200`): Retrieve/resume own exam analysis detail.
- `DELETE /v1/exam-analyses/{exam_analysis_id}` (`200`): Hard-delete a draft analysis.
- `PUT /v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}` (`200`): Upsert a subject result (`correct`, `wrong`, `unanswered`, `uncertain_correct`, `version`; `total_questions` derived from `scheduled_exam_subjects`).
- `DELETE /v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}?version=N` (`200`): Delete a subject result from a draft.
- `GET /v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}` (`200`): Retrieve one subject result and its question analyses ordered by `question_number`.
- `PUT /v1/exam-analyses/{exam_analysis_id}/subjects/{subject_id}/questions` (`200`): Batch upsert question analyses (`question_number`, `section_id`, `response_status`, `reason`, `solution_understanding`).
- `POST /v1/exam-analyses/{exam_analysis_id}/complete` (`200`): Validate and complete a draft, generate `exam_analysis_reports`, and record `ExamAnalysisCompleted`.
- `GET /v1/exam-analyses/{exam_analysis_id}/report` (`200`): Retrieve completed report projection (first assigned counselor/admin read sets `counselor_read_at`).
- `POST /v1/exam-analyses/comparison` (`200`): Compare 2–5 distinct completed analyses of one student across `>= 2` common subjects.
