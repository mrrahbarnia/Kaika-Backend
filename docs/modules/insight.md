# Insight Bounded Context

## Status

Approved domain specification for the Insight bounded context. Implementations must preserve these rules unless the project owner explicitly changes them.

## Responsibility and Ownership

The `insight` module is Kaika's diagnostic and prescriptive learning intelligence engine. It correlates a student's retrospective exam performance with their historical study planning and study session telemetry to uncover root-cause behavioral patterns, track long-term study habits, and deliver explainable, chart-ready reports.

### The module owns:

1. Lifecycle management of the `InsightReport` aggregate (from admin-triggered period generation through deterministic Dual-Track rule evaluation, LLM narrative synthesis, counselor review gate, 48-hour SLA auto-release, to student publication).
2. Controlled period-generation batch orchestration (`InsightGenerationRun` aggregate + `insight_generation_runs` table) enforcing non-overlapping non-failed periods via a PostgreSQL GiST exclusion constraint and chunk-level keyset resume cursor (`last_processed_student_id`).
3. Longitudinal memory and Dual-Track (`SUBJECT` + `SECTION`) pattern frequency tracking across a student's entire exam history (`StudentHabitLedger` / `StudentPattern`).
4. Recommendation efficacy, shared compliance credit (`SECTION` + parent `SUBJECT`), activation lifecycle (`ACTIVE`, `DORMANT_BACKLOG`, `AWAITING_RETEST`), frozen baseline metrics, and cross-month deferred retest verification (`StudentPrescription`).
5. Internal pre-aggregated study habit and exam projections (`insight_daily_telemetry`, `insight_block_question_results`, `insight_study_plan_projections`, and `insight_completed_exams`) built asynchronously from cross-module events.
6. Deterministic Dual-Track heuristic diagnostic rules, upcoming-exam section prioritization (Top-2 active repeating/woken sections per `SUBJECT`), proactive backlog wake-up, evidence dossiers, and structured chart payloads for frontend visualization.
7. Publication of thin transactional Outbox events when generation runs are requested, reports await counselor review or become visible to students, or Segment 2 nudges are emitted.

### The module does not own:

- Exams, answer sheets, score calculations, or question-level retrospective error analysis (`exam_analysis`).
- Daily study plans, scheduled blocks, or to-do lists (`study_planning`).
- Study rooms or live stopwatch sessions (`study`).
- User accounts, authentication, or platform roles (`identity`).
- Student-to-counselor assignment or relationship lifecycles (`counselor_relations`).
- Push notifications, SMS dispatch, or in-app notification center persistence (`notifications`).

Insight translates foreign identifiers from other contexts at its boundaries and maintains its own persistence models without cross-module foreign keys or direct cross-module database reads.

---

## Domain Model and Terminology

### Aggregate Root: `InsightGenerationRun`

Admin-triggered, crash-resumable batch execution record (`insight_generation_runs`) coordinating report drafting and Segment 2 nudges for a concrete date period:

- `id`: Unique domain identifier (`GenerationRunId`).
- `period_start_date` / `period_end_date`: Inclusive calendar boundaries (`Asia/Tehran`). Invariants: `period_start_date <= period_end_date`, inclusive days `>= 3` (`MIN_REPORT_PERIOD_DAYS = 3`, no upper cap), `period_end_date <= today_tehran`.
- **Non-Overlapping Non-Failed Periods:** Enforced lock-free in PostgreSQL via a GiST `ExcludeConstraint` on `daterange(period_start_date, period_end_date, '[]')` with `WHERE status <> 'FAILED'` (`ex_insight_generation_runs_no_overlap`). Failed runs release the period so an admin can retry cleanly.
- `requested_by_user_id`: Platform administrator who triggered the run (`UserId`).
- `status`: `GenerationRunStatus` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`).
- `last_processed_student_id`: Optional keyset cursor (`UserId | None`) persisted atomically once per 50-student chunk inside the chunk's write transaction alongside `batch_add_reports` and Outbox `StudentExamAnalysisNudgeRequested` rows, preventing duplicate Segment 2 nudges on mid-batch crash retries.
- `reports_created_count` / `nudges_emitted_count`: Monotonic non-negative counters updated atomically per chunk.
- `error_message`: Diagnostic summary populated only on `FAILED`.
- `started_at` / `completed_at` / `created_at` / `updated_at`: UTC tracking timestamps.

### Aggregate Root: `InsightReport`

- `id`: Unique domain identifier (`InsightReportId`).
- `generation_run_id`: Non-null originating generation run identifier (`GenerationRunId`, FK -> `insight_generation_runs.id` `ON DELETE RESTRICT`).
- `student_id`: Owning student user identifier (`UserId`).
- `period_start_date`: Calendar start date of the evaluation window (inclusive).
- `period_end_date`: Calendar end date of the evaluation window (inclusive).
- `exam_analysis_ids`: List of completed exam analyses evaluated in this period (`tuple[ExamAnalysisId, ...]`, at least 1).
- `status`: Lifecycle state (`InsightReportStatus`):
  - `GENERATING`: Background worker is aggregating telemetry and running deterministic heuristic rules.
  - `SYNTHESIZING`: PydanticAI LLM worker is drafting the empathetic narrative.
  - `PENDING_COUNSELOR_REVIEW`: Report is awaiting review by the assigned counselor.
  - `PUBLISHED`: Report is approved and permanently visible to the student.
  - `EXPIRED_AUTO_PUBLISHED`: Counselor did not act within the 48-hour SLA; report is published to the student with an automated release badge.
  - `REJECTED`: Counselor dismissed the report. The report is permanently hidden from the student.
- `evidence_payload`: Immutable structured JSONB holding the deterministic evidence cards, metrics, benchmarks, pattern classifications, chart data points, and hierarchical course groupings (`courses`).
- `narrative_text`: Empathetic Persian narrative generated by the LLM and grounded strictly in `evidence_payload`.
- `has_habit_telemetry`: Boolean indicating whether sufficient habit telemetry was available (Tier 2) or if it operated in cold-start exam-only mode (Tier 1).
- `reviewed_by_user_id`: Optional identifier (`UserId | None`) of the counselor or administrator who approved or rejected the report (for audit purposes).
- `counselor_reviewed_at`: UTC timestamp of counselor decision (`None` until decided).
- `counselor_read_at`: UTC timestamp of the first time an assigned counselor opened/viewed the report.
- `published_at`: UTC timestamp when the report became visible to the student (`None` if rejected or pending).
- `created_at` / `updated_at`: UTC tracking timestamps.

### Hierarchical Course Structure (`InsightCourseGroup`)

To provide an intuitive academic layout, findings are organized by parent course/subject:
- `course_id`: Parent subject/course identifier (`CatalogId`).
- `course_name`: Official Persian name of the subject (e.g. «ریاضی ۳», «زیست‌شناسی ۳»).
- `score_percentage`: Weighted Konkur score percentage across all completed exams in the 14-day window.
- `overview_narrative`: Concise, empathetic 1–2 sentence narrative synthesized by the LLM summarizing the student's activity and status in this course.
- `sections`: Tuple of child findings (`InsightReportSection`) belonging to this course (milestones or bottlenecks).
- **Silent Filter Policy:** Courses that do not achieve $\ge 80\%$ and have zero detected milestones or bottlenecks are completely omitted from the final report payload.

### Top-Level Finding Categories (`InsightCategory`)

Each section card is categorized under one of three explicit top-level categories:
1. `BOTTLENECK`: Active behavioral or pedagogical learning leak requiring remediation and structured prescription.
2. `PRESCRIPTION_MILESTONE`: Measured breakthrough where a student complied or partially complied with a previously prescribed remedy and achieved improvement (`IMPROVED` or `PARTIALLY_IMPROVED`). Emits stability action text («تثبیت تکنیک آموخته‌شده و انتقال به روتین دائم») without a new prescription, and liberates the course to address subsequent bottlenecks.
3. `SUSTAINED_MASTERY`: Triggered when the weighted Konkur score for the parent course is $\ge 80\%$. Celebrates stability («نقطه مطلوب پایدار»), advises the student to maintain their winning combination («حفظ ترکیب برنده و استمرار ریتم فعلی مطالعه»), freezes the complete winning habit blueprint in `diagnostic_facts` (`total_study_minutes`, `weekly_study_minutes`, per-block-kind/question-mode minute breakdown, and `total_attempted_questions`) for narrative grounding and future study-plan repetition, and suppresses sub-topic bottlenecks for that course.

### Aggregate Root: `StudentHabitLedger`

`StudentHabitLedger` is the unified aggregate root maintaining a student's behavioral patterns and active/pending prescriptions. All state mutations, progress increments, compliance evaluations, and outcome transitions are mediated directly through this root:

- `id`: Unique domain identifier (`StudentHabitLedgerId`).
- `student_id`: Owning student user identifier (`UserId`).
- `patterns`: Mapping of `(PatternType, CatalogId)` to `StudentPattern`.
- `prescriptions`: Collection of active and pending `StudentPrescription` entities.

#### Child Entity: `StudentPattern`

- `id`: Unique domain identifier (`PatternTrackerId`).
- `student_id`: Owning student user identifier (`UserId`).
- `pattern_type`: Identified behavioral pattern (`PatternType`):
  - `SPEED_DEFICIT`: Pacing or time-management bottleneck.
  - `EBBINGHAUS_DECAY`: Retention decay due to insufficient pre-exam review dosage.
  - `WINNING_FORMULA`: Positive superpower representing a proven balanced prep habit.
- `catalog_id`: Target identifier (`CatalogId`) — either a `SUBJECT` ID or a leaf `SECTION` ID.
- `catalog_scope`: Strictly non-null scope (`CatalogScope`: `SUBJECT` or `SECTION`).
- `subject_id`: Strictly non-null owning `SUBJECT` identifier (`CatalogId`), enforced by both domain validation (`InvalidPatternScopeSubjectError`) and PostgreSQL `CHECK` constraint (`ck_insight_patterns_scope_subject_consistency`: `(catalog_scope = 'SUBJECT' AND subject_id = catalog_id) OR (catalog_scope = 'SECTION' AND subject_id <> catalog_id)`).
- `status`: Lifecycle state of the pattern (`PatternStatus`):
  - `EMERGING`: Detected once in recent history.
  - `CONFIRMED`: Detected multiple times across the student's lifetime exam history.
  - `RESOLVED`: Cured by the student; not detected across 2 consecutive clean periods where that catalog (`SUBJECT` or tested `SECTION`) had 0 errors with $\ge 1$ exam testing it.
  - `DISMISSED`: Dismissed by counselor intervention.
  - *Relapse Reactivation:* If a previously `RESOLVED` pattern is re-detected in a subsequent exam, the master tracker preserves its stable identity (`PatternTrackerId`), reactivates to `CONFIRMED`, increments cumulative lifetime `occurrences_count`, and resets `resolved_at` to `None`.
- `occurrences_count`: Total lifetime detections of this pattern for this catalog.
- `first_detected_at`: UTC timestamp of the first occurrence.
- `last_detected_at`: UTC timestamp of the most recent occurrence.

#### Child Entity: `StudentPrescription`

- `id`: Unique domain identifier (`PrescriptionId`).
- `pattern_id`: Parent pattern identifier (`PatternTrackerId`, FK → `insight_student_patterns.id` `ON DELETE CASCADE`, which owns `student_id`).
- `report_id`: Source report identifier (`InsightReportId`, FK → `insight_reports.id` `ON DELETE CASCADE`).
- `prescription_type`: Actionable remedy (`PrescriptionType`):
  - `ADD_TIMED_TESTS`: Add timed test-solving blocks.
  - `INCREASE_REVIEW_DOSAGE`: Increase pre-exam review volume/frequency.
  - `STRENGTHEN_FOUNDATIONAL_PRACTICE`: Consolidate conceptual understanding through untimed practice blocks.
  - `ANCHOR_PRE_EXAM_REVIEW`: Shift review study units to the 48-hour window immediately preceding the exam.
- `target_catalog_id`: Target `SUBJECT` or leaf `SECTION` identifier (`CatalogId`).
- `activation_status`: Strictly non-null lifecycle activation state (`PrescriptionActivationStatus`):
  - `ACTIVE`: Surfaced as an actionable prescription card in the active report (`SUBJECT` habits, Top-2 repeating `SECTION` gaps, and proactively woken backlog sections).
  - `DORMANT_BACKLOG`: Persisted `SECTION` weakness that does not repeat in the next scheduled exam (or overflowed past the Top-2 active cap per `SUBJECT`). Never expired by cycle close; automatically wakes up (`DORMANT_BACKLOG -> ACTIVE`) when a future scheduled exam includes that section.
  - `AWAITING_RETEST`: `SECTION` prescription where the student already logged progress / achieved `COMPLIED` before the section was retested (or an active section went untested in a cycle). Preserved until a subsequent exam actually tests that section.
- `baseline_error_count` (`int >= 0`) and `baseline_error_rate` (`float` in `[0.0, 1.0]`): Strictly non-null baseline metrics frozen at prescription creation so cross-month deferred `SECTION` retests always compare against the exact triggering exam baseline.
- `prescribed_at`: UTC timestamp of prescription.
- `compliance_status`: Execution tracking state (`ComplianceStatus`):
  - `PENDING`: Awaiting student's subsequent study plans and sessions.
  - `COMPLIED`: Student executed $\ge 90\%$ of the prescribed target minutes (`completed_minutes * 10 >= target_minutes * 9`) in the observation window. **Shared Compliance Credit:** Completing a matching study block on leaf `SECTION` credits both the `SECTION` prescription AND any matching `PENDING` prescription on its parent `SUBJECT` simultaneously. If a `DORMANT_BACKLOG` prescription reaches `COMPLIED` through voluntary student study, it auto-transitions to `AWAITING_RETEST`.
  - `PARTIALLY_COMPLIED`: Student engaged and logged practice toward the prescription but completed $< 90\%$ of the prescribed dosage.
  - `IGNORED`: Student logged 0 practice minutes toward the prescription.
- `outcome_status`: Measured impact state (`OutcomeStatus`), evaluated at cycle close against each pending prescription's frozen `(baseline_error_count, baseline_error_rate)` strictly across eligible post-creation exams testing its `target_catalog_id` (`exam_date >= prescribed_date` in `Asia/Tehran`, with a full 2-day grace window `exam_date >= prescribed_date + 2 days` for `ANCHOR_PRE_EXAM_REVIEW`). Once an eligible exam tests the catalog, any still-`PENDING` compliance is finalized immediately alongside the clinical outcome:
  - `PENDING`: Awaiting a period with at least one eligible post-creation exam testing that `SUBJECT` or `SECTION`.
  - `IMPROVED`: Student complied or partially complied (`COMPLIED` / `PARTIALLY_COMPLIED`), and aggregated errors for this symptom across eligible exams testing that catalog dropped to 0 (`current_error_count == 0` or `current_error_rate == 0.0`).
  - `PARTIALLY_IMPROVED`: Student complied or partially complied (`COMPLIED` / `PARTIALLY_COMPLIED`), and aggregated error rate decreased compared to `baseline_error_rate` (`current_error_rate < baseline_error_rate`), with raw count fallback when `baseline_error_rate == 0.0`.
  - `UNRESOLVED`: Error rate persisted or increased compared to the frozen baseline (regardless of compliance; `(IGNORED, UNRESOLVED)` preserves Clinical Continuity Lock and 50% `MICRO_DOSING_RESTART`).
  - `NOT_EVALUATED`: Terminal non-creditable outcome used when a prescription cannot be clinically credited — specifically when an `IGNORED` (0-minute) prescription sees improved exam errors (preventing unearned cures), when an untested `SUBJECT` prescription expires as `IGNORED`, when a prescription is superseded by a newer one for the same pattern, or when a counselor rejects the parent report (`cancel` / `cancel_prescriptions_for_report`). Skipped in `resolve_prescription_follow_ups` so it never shadows real milestones or locks.

---

## Lifecycle and Invariants

1. **Controlled Admin-Triggered Period Generation & Period Singularity:** Period report generation is triggered explicitly by a platform administrator via `POST /v1/insight/admin/reports/generate` (replacing the legacy daily sliding cron job). An `InsightGenerationRun` enforces `period_start_date <= period_end_date`, inclusive length `>= 3` days, `period_end_date <= today_tehran`, and strict non-overlap among non-failed runs, then publishes `InsightPeriodGenerationRequested` to the Outbox for chunk-atomic, cursor-resumable drafting. Exactly one `InsightReport` exists per `(student_id, period_start_date, period_end_date)`. The standalone scheduler retains only `insight-sla-auto-release` (30-minute interval).
2. **Tri-State Student Segmentation at Period Close:**
   - *Segment 1 (Active with Exam):* If the student has $\ge 1$ completed exam analysis during the 14-day window, the scheduler triggers full bi-weekly report generation.
   - *Segment 2 (Active without Exam):* If the student logged study sessions or completed plans during the 14-day window but has zero completed exams, the scheduler skips report generation and publishes a `StudentExamAnalysisNudgeRequested` event to send an encouraging activation push notification.
   - *Segment 3 (Inactive):* If the student has zero exams and zero study activity, they are skipped silently without compute, notification, or database overhead.
3. **Immutability of Published Reports:** Once an `InsightReport` reaches `PUBLISHED`, `EXPIRED_AUTO_PUBLISHED`, or `REJECTED`, its `evidence_payload` and `narrative_text` are strictly immutable.
4. **Counselor Gatekeeping:**
   - Reports belong strictly to the student (`student_id`). Counselors access reports dynamically based on active assignments managed by `CounselorRelations`.
   - If the student currently has an assigned counselor at report synthesis time, the report transitions to `PENDING_COUNSELOR_REVIEW`.
   - Counselors have a binary gate: `APPROVE` or `REJECT`. Counselors cannot edit or alter report text or metrics.
   - `APPROVE` transitions the report immediately to `PUBLISHED` (`published_at = NOW()`).
   - `REJECT` transitions the report to `REJECTED`. A rejected report is permanently hidden from the student and suppresses pattern counters for that run.
5. **48-Hour SLA Auto-Release:**
   - A centralized periodic scheduler checks for reports in `PENDING_COUNSELOR_REVIEW` where `created_at <= NOW() - 48 hours`.
   - Expired reports transition automatically to `EXPIRED_AUTO_PUBLISHED`, releasing the report to the student with an automated release indicator.
6. **Independent Students (No Counselor):**
   - If a student has no assigned counselor when the report is synthesized, it transitions directly to `PUBLISHED`.
7. **Lifetime History Inspection:** Pattern confirmation evaluates the student's complete historical record in PostgreSQL to identify long-term recurring habits.

---

## Deterministic Diagnostic Heuristics

The engine evaluates telemetry through deterministic heuristics curated from experienced counseling methodology. Rather than relying on arbitrary, fragile fixed percentage cutoffs across the board, the engine uses a **Ranked Dominant Symptoms & Adaptive Dosage** framework:

1. **Ranked Symptom Identification:** Within each subject, error and unanswered reasons are ranked by lost marks. If a specific reason emerges as a primary/dominant factor for lost points in that subject, it is confirmed as an active exam symptom.
2. **Habit Telemetry Audit:** The engine audits the student's actual habit telemetry over the preceding window (e.g. 14 days) to measure the *dosage* and *recency* of the known remedial activity.
3. **Adaptive Prescription Scaling:** Because test day proved the symptom occurred, whatever prior preparation took place was objectively insufficient. The engine delivers a scaled, context-aware prescription tailored to the observed dosage.

### Rule 1: Poor Time Management Bottleneck (`SPEED_DEFICIT`)
- **Exam Trigger:** For Subject $X$, `reasons_count["POOR_TIME_MANAGEMENT"] > 0` (`mark_impact = float(time_management_errors)`).
- **Foundational Mastery Gate (< 50% Overall Accuracy Across All Question Modes):** Pattern evaluators are strictly stateless (no `pending_prescriptions` input): if `habit_summary` has $\ge 20$ attempted questions across **all** question modes (`EDUCATIONAL`, `PRACTICE`, `TIMED`, `EXAM`, `REVIEW`) and overall accuracy (`total_correct / total_attempted`) is $< 50\%$, the engine suppresses timed drills and prescribes `STRENGTHEN_FOUNDATIONAL_PRACTICE` (35% of weekly subject study minutes, clamped to $[60, 150]$ in 15-minute increments, default 90 minutes). Continuation wording (`استمرار...`), deepening focus, graduation, and tactical pivots are owned downstream by each pattern's `PatternEvaluator.adapt(...)` method dispatched through `adapt_prescription_from_clinical_history`.
- **Granular Pace Evaluation (Timed, Practice, and Exam Modes Only):** If the student passes the foundational gate and has $\ge 20$ attempted questions with $> 0$ total seconds across active test-solving modes (`PRACTICE`, `TIMED`, `EXAM` — deliberately excluding untimed `EDUCATIONAL` blocks where students study descriptive solutions and `REVIEW` question blocks), actual pace (`relevant_seconds / relevant_attempted`) is compared against the curriculum-aware Konkur benchmark (`standard_pace_seconds`, default 80s):
  - *Difficulty Gap (`pace_ratio <= 1.0`):* Home pace is at or faster than the standard benchmark, yet exam time-management errors still occurred — indicating home practice questions are likely easier than exam questions. Prescribes `ADD_TIMED_TESTS` focused on exam-level challenging questions under standard pace (Tier 1 dosage: 20% weekly study, clamped to $[30, 90]$, default 45 minutes).
  - *Tier 1 (`1.0 < pace_ratio <= 1.30`):* Minor pace deficit. Prescribes `ADD_TIMED_TESTS` using standard pace and deficit-time technique (20% weekly study, clamped to $[30, 90]$, default 45 minutes).
  - *Tier 2 (`1.30 < pace_ratio <= 1.70`):* Moderate pace deficit. Prescribes `ADD_TIMED_TESTS` with stepped pace target `round(standard_pace * 1.25)` and cross-and-minus triage (30% weekly study, clamped to $[45, 120]$, default 60 minutes).
  - *Tier 3 (`pace_ratio > 1.70`):* Severe pace deficit. Prescribes `STRENGTHEN_FOUNDATIONAL_PRACTICE` with discipline-tailored open-time practice (35% weekly study, clamped to $[60, 150]$, default 90 minutes): computational subjects target solution archetypes and calculation fluency (`تیپ‌بندی و افزایش سرعت محاسبات`), while memorizing/conceptual subjects target statement analysis, test traps, and smoother option selection (`تحلیل نکات، دام‌های تستی و روان‌سازی انتخاب گزینه`).
- **Fallback (Insufficient Question Telemetry):** When $< 20$ attempted questions or zero question seconds are logged, prescribes `ADD_TIMED_TESTS` (Tier 1 dosage) and surfaces `unreported_blocks_count` when executed blocks lack question result reports.

### Rule 2: Ebbinghaus Forgetting Decay (`EBBINGHAUS_DECAY`)
- **Exam Trigger:** Questions in Subject $X$ marked with `QuestionReason.FORGOTTEN` are $\ge 2$ (minimum noise floor; cross-pattern prioritization is handled by `curate_primary_bottlenecks_per_catalog` via proportional `error_rate`).
- **Adaptive Dosage & Study Capacity:** Standard review dosage is calculated as $18\%$ of the student's period-normalized weekly study volume in that catalog, clamped to $[30, 90]$ minutes in 15-minute increments (default 45 minutes if study time is 0). For cumulative `INCREASE_REVIEW_DOSAGE` prescriptions, the 2-week target is $2 \times \text{standard\_dosage}$; for per-exam `ANCHOR_PRE_EXAM_REVIEW` prescriptions, `target_minutes` is the single-exam 48h dosage (`standard_dosage`, 30–90 minutes).
  - *Period-Normalized Weekly Capacity:* Because admin-triggered reporting periods have flexible inclusive lengths (`>= 3` days, unbounded upper limit), weekly study volume is derived via `calculate_weekly_study_minutes(total_study_minutes, period_days)` as $\text{round}(\text{total\_study\_minutes} \times 7 / \text{period\_days})$ (returning `0` when `total_study_minutes <= 0` or `period_days <= 0`). Existing downstream dosage clamps (`[30, 90]`, `[45, 120]`, `[60, 150]`) bound short-window spikes without relying on fixed 14-day week splitting.
- **Temporal Proximity & 7-Day Pre-Exam Review Horizon:**
  To ensure dimensional alignment with 1-week standard dosage and prevent post-exam review leakage across multi-exam timelines:
  - *7-Day Review Horizon (`prior_7d_review_minutes`):* Evaluates review minutes within the 7 days leading to each exam (`[snap.exam_date - 7 days, snap.exam_date]`) against the 1-week `standard_dosage`.
  - *48-Hour Pre-Exam Window (`pre_exam_48h_minutes`):* Measures review minutes within the 48 hours immediately preceding each specific exam (`[snap.exam_date - 2 days, snap.exam_date]`, `PRE_EXAM_REVIEW_WINDOW_DAYS = 2`) using daily telemetry buckets (`daily_review_minutes`).
  - *Case A (Severe Review Deficit - `prior_7d_review_minutes < standard_dosage`):*
    - *Diagnosis:* Insufficient review dosage during the pre-exam week leading to poor retention.
    - *Headline:* «افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون»
    - *Prescription:* Increase review study units (`واحدهای مطالعاتی مرور`) in the weekly schedule.
  - *Case B (Premature Review / Temporal Decay - `prior_7d_review_minutes >= standard_dosage` but `pre_exam_ratio < 0.25`):*
    - *Diagnosis:* Reviews were conducted too far in advance, allowing neural pathways to decay before exam day.
    - *Headline:* «فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها»
    - *Prescription:* `ANCHOR_PRE_EXAM_REVIEW` — Shift review study units to the 48-hour window prior to each exam (`انتقال واحدهای مطالعاتی مرور به ۴۸ ساعت پیش از آزمون`), with `target_minutes` equal to the single-exam dosage (`standard_dosage`, 30–90 min) formatted via `format_pre_exam_anchor_target_text` (`اختصاص X دقیقه در ۴۸ ساعت پیش از هر آزمون`). Compliance is verified across **unique eligible exam dates** (`exam_date >= prescribed_date + 2 days`) using clamped per-exam averaging ($M_{\text{rep}} = \frac{1}{K}\sum \min(M_i, T)$) recorded idempotently as a high-water mark (`max`) to prevent cross-exam leakage and retry double-counting. Once an eligible exam tests the catalog, compliance and outcome close immediately (`COMPLIED` / `PARTIALLY_COMPLIED` + improvement → `IMPROVED` / `PARTIALLY_IMPROVED` milestone; `IGNORED` + improvement → `NOT_EVALUATED`; persistent/worsened errors → `UNRESOLVED`). When no eligible exam occurs yet (national test calendar breaks or short admin-triggered periods), untested anchor prescriptions remain alive for a fixed 30-day calendar horizon (`ANCHOR_PRE_EXAM_REVIEW_MAX_AGE = 30 days` relative to `evaluated_at`) before retiring cleanly to `(IGNORED, NOT_EVALUATED)`.
  - *Case C (Passive Review Illusion - `prior_7d_review_minutes >= standard_dosage` and `pre_exam_ratio >= 0.25`):*
    - *Diagnosis:* Adequate and timely review logged, yet forgotten errors persist. Indicates passive re-reading and illusion of competence rather than cognitive retrieval.
    - *Headline:* «نیاز به تغییر روش مرور از روخوانی به بازیابی فعال»
    - *Prescription:* `INCREASE_REVIEW_DOSAGE` — Transition from passive re-reading to active retrieval practice (self-testing, covering notes). Mechanical dosage tracking continues under review volume while qualitative coaching guides technique shift, with clinical validation evaluated via next-exam `OutcomeStatus`.
- **Primary Bottlenecks Curation & Stateful Feedback (`curate_primary_bottlenecks_per_catalog`):**
  - Resolves at most one primary bottleneck per catalog/section.
  - **Clinical Continuity Lock:** If the student has an active/recent prescription for this catalog with `outcome_status == UNRESOLVED`, the engine strictly remains locked on that exact same bottleneck pattern—even if competing patterns exhibit higher error rates—ensuring therapeutic continuity until the deficit is resolved.
  - **Adaptive Prescription Policy (`adapt_prescription_from_clinical_history` → `PatternEvaluator.adapt`):** During Clinical Continuity Lock, the engine first resolves effective compliance from logged minutes when a prior `UNRESOLVED` prescription's `compliance_status` is still `PENDING`, then dispatches adaptation to the owning `PatternEvaluator.adapt(...)`, returning a complete `AdaptedPrescription` (including adapted `headline`, `prescription_type`, `target_minutes`, and `action_text`):
    * *Tactical Pivots (Complied or Partially Complied with Unresolved Outcome):*
      - `SPEED_DEFICIT`: If prior was `ADD_TIMED_TESTS`, pivots to `STRENGTHEN_FOUNDATIONAL_PRACTICE` (concept mastery / calculation precision over stopwatch pressure) with a strategy-pivot headline. If prior was `STRENGTHEN_FOUNDATIONAL_PRACTICE`, graduation requires verified mastery: when `candidate` is `ADD_TIMED_TESTS` and either evaluated pace telemetry (`pace_ratio` present: Difficulty Gap / Tier 1 / Tier 2) or `>= 20` reported questions passed the `< 50%` foundational gate (`total_attempted_questions >= 20`), the student graduates via `GRADUATE_FOUNDATION_TO_TIMED` (preserving the exact Tier/stepped-pace `ADD_TIMED_TESTS` dosage and `action_text` with transition headline «عبور از مرحله پایه‌ای و ورود به بهبود سرعت تست‌زنی»). Otherwise—whether still in the `< 50%` Foundational Gate / Tier 3 (`> 1.7x`) **or** in an unverified blind fallback (`< 20` reported questions and no `pace_ratio`)—the engine keeps `STRENGTHEN_FOUNDATIONAL_PRACTICE` with continuation headline («استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی») and deepens action focus (`MAINTAIN_FOUNDATION_DEEPEN_FOCUS`).
      - `EBBINGHAUS_DECAY`: If prior was `INCREASE_REVIEW_DOSAGE`, pivots to `ANCHOR_PRE_EXAM_REVIEW` in the 48h pre-exam window (converting dosage to the per-exam 48h unit formatted via `format_pre_exam_anchor_target_text`) with discipline-tailored wording (formula recall + re-solving marked questions for computational; quick key-point recall + marked tests for memorizing) and a matching pivot headline. If already pre-exam anchored, pivots to active retrieval via test-solving inside the 48h pre-exam window (`PIVOT_PASSIVE_TO_ACTIVE_QUESTION_REVIEW`, headline «تغییر روش مرور ۴۸ ساعت پیش از آزمون به بازیابی فعال با حل تست», tailored for computational solution-reading vs. memorizing text-reading), preventing illusion of competence.
    * *Micro-Dosing & Low Friction (Ignored with Unresolved Outcome):* Cuts target minutes by 50% (floor 15 minutes), retains `candidate.headline` so the concrete exam diagnosis remains visible, formats cumulative targets via `format_prescription_target_text` and per-exam `ANCHOR_PRE_EXAM_REVIEW` targets via `format_pre_exam_anchor_target_text` without inventing untracked daily minute cadences, and provides a compassionate, guilt-free re-entry action text (`MICRO_DOSING_RESTART`). For `SPEED_DEFICIT`, micro-dosing still respects the Foundational Mastery Gate / Tier 3 safety guard and never prescribes `ADD_TIMED_TESTS` when current telemetry demands `STRENGTHEN_FOUNDATIONAL_PRACTICE`.
  - **Milestone Liberation:** If the previous prescription achieved `IMPROVED` or `PARTIALLY_IMPROVED` (measured via normalized error rate reduction), that achievement is registered as a `PRESCRIPTION_MILESTONE`, and the catalog is liberated so another detected bottleneck can be evaluated.
  - **Proportional Error Rate Framework & Intra-Period Trajectory (`IntraPeriodTrend`):**
    - Multi-exam timelines within a cycle are ordered chronologically by `(exam_date, exam_analysis_id)` and classified with `intra_period_trend`:
      * `IMPROVING`: Triggered earlier in the cycle but finished **clean** on the latest exam. Scales `target_minutes` to a 50% consolidation dose (rounded to 15-minute increments; 30-minute floor for 2-week cumulative prescriptions, 15-minute floor for per-exam `ANCHOR_PRE_EXAM_REVIEW`) with consolidation wording.
      * `REGRESSING`: Started clean earlier in the cycle and triggered on the latest exam. Retains the latest triggered exam as representative evidence and applies full remedial dosage.
      * `VOLATILE`: Oscillated (`triggered -> clean -> triggered`) across 3+ exams. Retains the latest triggered exam evidence and applies full remedial dosage.
      * `STABLE`: Single exam (`ISOLATED`) or consistently triggered (`PERSISTENT`).
    - When ranking candidate bottleneck patterns for a catalog (e.g. `SPEED_DEFICIT` vs `EBBINGHAUS_DECAY`), still-active bottlenecks (`STABLE`, `REGRESSING`, `VOLATILE`) take priority over already-clean-in-latest-exam `IMPROVING` bottlenecks. Among equal activity status, severity is measured by the ratio of symptom errors to total questions tested in that section ($\text{error\_rate} = \frac{\text{symptom\_errors}}{\text{total\_questions}}$) rather than raw counts. A pattern with 3 errors out of 10 questions ($30\%$) carries heavier weight than 10 errors out of 100 questions ($10\%$).
  - Ties are broken via discipline-specific nature: computational subjects prioritize `SPEED_DEFICIT` (weight 2.0 vs 1.0), whereas descriptive/reading subjects prioritize `EBBINGHAUS_DECAY` (weight 2.0 vs 1.0).
  - Selected bottlenecks across all subjects are sorted descending by active status and normalized error rate.
- **Discipline-Specific Pedagogical Techniques:**
  - *Computational Subjects (ریاضی، حسابان، هندسه، گسسته، فیزیک):* Focus on re-solving starred questions, formula retrieval sheets, and solving key archetype problems without looking at answer keys.
  - *Memorizing/Conceptual Subjects (زیست، شیمی، ادبیات، معارف، عربی، دروس انسانی):* Focus on active recall, covering test questions and retrieving answers, and self-explanation of concepts without consulting summaries.
- **Action Text Phrasing:** Cumulative prescriptions explicitly state weekly dosage and 2-week cycle total (`(اختصاص X دقیقه در هر هفته (در مجموع Y دقیقه برای دو هفته آینده))`); per-exam `ANCHOR_PRE_EXAM_REVIEW` prescriptions explicitly state the single-exam 48h window target (`(اختصاص X دقیقه در ۴۸ ساعت پیش از هر آزمون)`).

### Rule 3: The Winning Formula (`WINNING_FORMULA` - Personalized Superpower)

> [!NOTE]
> **وضعیت فعلی (Status):** الگوی سوپرپاورها (`WINNING_FORMULA`) در فاز کنونی به صورت موقت در پایپ‌لاین ارزیابی غیرفعال (Dormant/Disabled) شده است تا تمرکز ارزیابی و نسخه‌ها منحصراً بر گلوگاه‌های یادگیری (`SPEED_DEFICIT` و `EBBINGHAUS_DECAY`) معطوف باشد. کدهای ارزیابی و پرامپت‌ها در لایه‌های مختلف کامنت شده‌اند، اما تعاریف Enum دیتابیس برای حفظ سازگاری دست‌نخورده باقی مانده‌اند.

Rather than enforcing an arbitrary global accuracy standard (such as 75%), the engine evaluates success through **Ipsative (self-referenced) benchmarks**:

- **Personalized Exam Triggers (Any of the following):**
  1. *Personal Breakthrough:* Score in Subject $Y$ is $\ge 10\%$ above the student's own historical moving average for that subject.
  2. *Intra-Exam Champion:* Subject $Y$ was the student's highest-performing or lowest-error subject on this exam.
  3. *Deficit Elimination Milestone:* An unforced error previously hurting the student (e.g. `POOR_TIME_MANAGEMENT` or `FORGOTTEN`) dropped to zero on this exam.
- **Habit Telemetry Investigation (Closed-Loop Attribution):**
  - The engine audits the student's prior 14-day telemetry to uncover the behavioral reason behind the win (e.g., Did `POOR_TIME_MANAGEMENT` vanish because the student completed 3 `TIMED` question blocks? Did `FORGOTTEN` drop because a pre-exam `REVIEW` block was completed?).
- **Collaborative Hypothesis & Tone (Scientific Humility):**
  - *Single Detection (Level 1):* The engine explicitly avoids overconfident, arrogant claims (e.g., avoiding *"this is your secret formula"* or *"the reason is completely obvious"*). Instead, it frames the insight as a **collaborative hypothesis**:
    > *«علی جان، درصد تو در ریاضی رشد چشمگیری داشت. بررسی عاداتت نشان می‌دهد اضافه کردن ۲ واحد تست زمان‌دار احتمالاً محرک اصلی این جهش بوده است. نظرت چیست در دو هفته آینده هم این روش را تکرار کنیم تا با هم از اثربخشی آن مطمئن شویم؟»*
  - *Multi-Exam Confirmation (Level 2+):* Language escalates confidence once the positive habit-to-outcome link has been proven repeatedly across multiple tests.

### Dual-Track (`SUBJECT` + `SECTION`) Architecture & Maze/Ghalamchi Syllabus Integration

Because students log study blocks at leaf `SECTION` granularity while `exam_analysis` captures both `SUBJECT`-level scores and exact `SECTION`-level errors & `tested_section_ids` from official `ScheduledExam` calendars (`MAZE` / `GHALAMCHI`), the engine runs two complementary tracks in parallel and groups all active cards hierarchically under their parent `SUBJECT`:

1. **Track 1 — `SUBJECT` Habit Diagnosis (`catalog_scope = SUBJECT`):**
   - Rolls up all child `SECTION` telemetry (`HabitTelemetrySnapshot`, `QuestionBlockTelemetrySummary`, and 48h pre-exam review minutes) into parent `SUBJECT` totals (`rollup_telemetry_to_subjects`, `rollup_date_catalog_minutes_to_subjects`) without double-counting direct `SUBJECT` rows.
   - Evaluates `SUBJECT` timelines across all completed exams in the period (aggregating shared subjects seamlessly across Maze and Ghalamchi) and curates at most **1 transferable habit prescription per `SUBJECT`** (suppressed if `SUSTAINED_MASTERY >= 80%`).
2. **Track 2 — `SECTION` Surgical Gap Diagnosis (`catalog_scope = SECTION`):**
   - Joins each leaf `SECTION` 1:1 with its exact `SECTION`-level telemetry (`habits` and `question_summaries`), using the parent subject's `total_questions` as the error-rate denominator (`section_errors / subject_total_questions`) and centralized thresholds (`SPEED_DEFICIT_MIN_ERRORS = 1`, `EBBINGHAUS_DECAY_MIN_ERRORS = 2`).
   - **Divergent Maze / Ghalamchi Budget Safety:** Builds each `SECTION`'s exam timeline and period stats **strictly from exams where `section_id in tested_section_ids`** (for subjects the student actually analyzed). Tested sections with 0 errors produce explicit clean snapshots (verifying genuine `IMPROVED` cures and `consecutive_clean_count`), whereas sections absent from an exam's budget are never fabricated as clean exams.
   - **Active Provider Inference & Upcoming Lookahead:** Infers each student's active provider(s) (`MAZE`, `GHALAMCHI`, or both) by combining providers from the current period's exams with any provider for which the student completed at least one of that provider's last `ACTIVE_PROVIDER_RECENT_EXAMS_LOOKBACK` (2) scheduled exams (`exam_date <= period_end_date`) in the active `(curriculum_id, exam_season_id)` via `ScheduledExamScheduleLookup.get_recent_scheduled_exam_ids_per_provider` (surviving arbitrarily long provider calendar breaks while dropping providers after 2 consecutive missed exams), then queries `ScheduledExamScheduleLookup.get_next_scheduled_exams` for the next `ScheduledExam` (`exam_date > period_end_date`) per active provider and takes the **union** of their syllabi.
   - **Proactive Backlog Wake-Up & Top-2 Active Cap (`MAX_ACTIVE_REPEATING_SECTIONS_PER_SUBJECT = 2`):**
     - **Zero Memory Loss:** Every detected weak `SECTION` is persisted in `StudentHabitLedger`. Non-repeating sections are parked as `DORMANT_BACKLOG` (never expired by cycle close).
     - **Proactive Wake-Up:** Existing `DORMANT_BACKLOG` `SECTION` prescriptions whose `section_id` appears in an upcoming exam wake up (`DORMANT_BACKLOG -> ACTIVE`) alongside newly detected repeating sections.
     - **Ranking & Top-2 Cap per `SUBJECT`:** Repeating and woken candidates per `SUBJECT` are ranked descending by `(is_dual_provider_repeat, is_locked_or_woken, error_rate)`. At most **2** become `ACTIVE` report cards (enriched with `upcoming_exam_titles`, `is_backlog_wakeup`, `is_dual_provider_repeat`, `still_not_understood_count`, and `shared_credit_with_subject`); overflow rank `3+` newly detected signals park in `DORMANT_BACKLOG`.
   - **Shared Compliance Credit:** When a student executes a matching study block on leaf `SECTION`, `handle_study_block_session_completed` resolves the owning `subject_id` via `CatalogItemLookup` and credits both the `SECTION` prescription and any matching `PENDING` parent `SUBJECT` prescription simultaneously.

### Anti-Anxiety & High-Leverage Focus Principle
To prevent cognitive overload and student defeatism:
1. **Bounded Dual-Track Focus:** At most **1 `SUBJECT` habit bottleneck** + **Top 2 repeating/woken `SECTION` surgical cards** per `SUBJECT` in each report, with shared compliance credit preventing double workload whenever both tracks share the same remedy type.
2. **Proximal Incremental Prescriptions (ZPD):** Prescriptions are calibrated to the student's current baseline rather than unrealistic leaps (e.g., if a student currently logs 0% timed tests, the remedy prescribes adding just *one* 60-minute timed block this week, rather than demanding an unachievable 35% ratio).

### Cold-Start Handling (Tier 1: Exam-Only Mode)
- If the student has $< 7$ days of recorded study plans or sessions in the 14 days prior to the exam, the engine runs in **Exam-Only Mode** (`has_habit_telemetry = false`).
- It extracts deep exam-only diagnostics (such as the ratio of Skill errors vs. Knowledge errors, or negative mark penalties from `HESITATION_BETWEEN_OPTIONS`).
- It generates an **Activation Bridge** in the narrative: educating the student that logging study blocks and sessions in Kaika for their next 14 days will unlock root-cause mathematical proof.

---

## Evidence Payload & Chart Contract

To allow frontend clients to render native charts directly linked to report narrative sections, `evidence_payload` is structured into typed cards:

```json
{
  "summary": {
    "total_superpowers": 1,
    "total_bottlenecks": 1,
    "has_habit_telemetry": true
  },
  "sections": [
    {
      "section_id": "speed_deficit_chemistry",
      "category": "BOTTLENECK",
      "pattern_type": "SPEED_DEFICIT",
      "catalog_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
      "headline": "کمبود تست‌های زمان‌دار در درس شیمی",
      "narrative": "علی جان، در آزمون اخیر ۶ تست شیمی به دلیل کمبود وقت بی‌پاسخ ماند...",
      "chart": {
        "chart_type": "RATIO_COMPARISON",
        "student_value": 11,
        "recommended_value": 35,
        "unit": "PERCENT",
        "labels": ["درصد تست زمان‌دار شما", "حداقل پیشنهادی"]
      }
    }
  ]
}
```

Supported `chart_type` values include:
- `RATIO_COMPARISON`: Comparing student practice ratios against recommended benchmarks.
- `ERROR_DISTRIBUTION`: Breakdown of Knowledge vs. Skill vs. Environmental errors.
- `LONGITUDINAL_FREQUENCY`: Historical occurrence count across past exams.

---

## Internal Telemetry Projections

`insight` maintains lean internal tables updated asynchronously via domain events:

### Table: `insight_daily_telemetry`
Pre-aggregates daily subject-level study time and question counts:
- `id`: `UUID PK`
- `student_id`: `UUID NOT NULL`
- `date`: `DATE NOT NULL`
- `catalog_id`: `UUID NULLABLE` (`NULL` represents uncategorized/free study sessions)
- `planned_minutes`: `INTEGER DEFAULT 0` (kept synchronized via revision-safe deltas from study-plan lifecycle events and counselor disconnect cleanup)
- `actual_minutes`: `INTEGER DEFAULT 0`
- `unplanned_minutes`: `INTEGER DEFAULT 0`
- `study_minutes`: `INTEGER DEFAULT 0`
- `review_minutes`: `INTEGER DEFAULT 0`
- `video_minutes`: `INTEGER DEFAULT 0`
- `timed_question_minutes`: `INTEGER DEFAULT 0`
- `practice_question_minutes`: `INTEGER DEFAULT 0`
- `educational_question_minutes`: `INTEGER DEFAULT 0`
- `exam_question_minutes`: `INTEGER DEFAULT 0`
- `review_question_minutes`: `INTEGER DEFAULT 0`
- `question_blocks_executed_count`: `INTEGER DEFAULT 0`
- Unique constraint: `UNIQUE NULLS NOT DISTINCT (student_id, date, catalog_id)`

### Table: `insight_study_plan_projections`
Single denormalized projection table tracking plan-level ownership, revision watermarks, domain creation timestamps, deletion tombstones, and typed learning-block snapshots (`blocks` JSONB) so `StudyPlanCreated`, `StudyPlanRevised`, `StudyPlanDeleted`, and `CounselorRelationDisconnected` remain atomic, idempotent, and out-of-order safe without reading `study_planning` tables:
- `plan_id`: `UUID PK`
- `student_id`: `UUID NOT NULL`
- `creator_id`: `UUID NOT NULL`
- `plan_date`: `DATE NOT NULL`
- `plan_created_at`: `TIMESTAMPTZ NOT NULL` (domain creation instant from `study_planning`, used for cutoff parity on counselor disconnect)
- `blocks`: `JSONB NOT NULL DEFAULT '[]'` (list of `{block_id, catalog_id, block_kind, planned_minutes, question_mode}` entries for learning blocks)
- `revision`: `INTEGER DEFAULT 1`
- `is_deleted`: `BOOLEAN DEFAULT FALSE`

---

## Events

### Consumed Inbound Events:
- `ExamAnalysisCompleted` (from `exam_analysis`): Records the completed exam analysis for evaluation in the active 14-day cycle.
- `StudyBlockSessionCompleted` (from `study_planning`): Updates `actual_minutes`, block-kind/question-mode telemetry columns, and prescription compliance progress.
- `StudySessionCompleted` (from `study`): Updates `actual_minutes`, `unplanned_minutes`, and `study_minutes` for live unplanned stopwatch sessions (`plan_block_id is None`).
- `QuestionReportSubmitted` (from `study_planning`): Upserts reported attempted/correct/wrong/unanswered question counts per block in `insight_block_question_results`.
- `StudyPlanCreated` / `StudyPlanRevised` / `StudyPlanDeleted` (from `study_planning`): Atomically synchronizes `insight_study_plan_projections` (including `blocks` JSONB) and applies revision-safe batched `planned_minutes` deltas to `insight_daily_telemetry` for both `SELF` and `COUNSELOR` plans.
- `CounselorRelationDisconnected` (from `counselor_relations`): Atomically marks future (`plan_date > tehran_date`, `plan_created_at <= occurred_at`) counselor-authored plan projections deleted and reverses their `planned_minutes` while preserving past/current-day counselor plans and future `SELF` plans.

### Published Outbound Events:
- `InsightPeriodGenerationRequested` (schema v1): Published when an admin triggers a new `InsightGenerationRun` to execute chunk-atomic report drafting & Segment 2 nudging asynchronously via the Outbox worker.
  - Fields: `run_id`, `period_start_date`, `period_end_date`, `requested_by_user_id`.
- `InsightReportAwaitingCounselor` (schema v1): Published when a report enters `PENDING_COUNSELOR_REVIEW` to trigger counselor push notifications.
  - Fields: `report_id`, `student_id`, `period_start_date`, `period_end_date`.
- `InsightReportPublished` (schema v1): Published when a report becomes visible to the student (`PUBLISHED` or `EXPIRED_AUTO_PUBLISHED`) to trigger student push notifications.
  - Fields: `report_id`, `student_id`, `period_start_date`, `period_end_date`, `is_auto_released`.
- `StudentExamAnalysisNudgeRequested` (schema v1): Published during a generation run for students who logged actual study minutes (`actual_minutes > 0`) but had zero completed exams, triggering an activation/re-engagement notification.
  - Fields: `student_id`, `period_start_date`, `period_end_date`, `study_minutes` (sum of `actual_minutes` logged across the period).

---

## HTTP API

All endpoints live under `/v1/insight`.

### Admin Period-Generation Endpoints (Implemented):
- `POST /v1/insight/admin/reports/generate` (`202 Accepted`): Validates `period_start_date` / `period_end_date`, persists a non-overlapping `InsightGenerationRun`, and records `InsightPeriodGenerationRequested` to the Outbox atomically. Returns `400` on invalid dates, `401`/`403` for non-admins, and `409` on overlapping non-failed runs.
- `GET /v1/insight/admin/reports/runs/{run_id}` (`200 OK`): Returns the status, chunk resume cursor, and counters for one generation run (`404` if not found).
- `GET /v1/insight/admin/reports/runs` (`200 OK`): Lists recent generation runs ordered newest-first (`limit` query param `1..100`, default `20`).

### Student Endpoints:
- `GET /v1/insight/reports`: Lists published reports for the authenticated student (`status IN (PUBLISHED, EXPIRED_AUTO_PUBLISHED)`). Supports cursor pagination.
- `GET /v1/insight/reports/{report_id}`: Retrieves full report detail (evidence cards, charts, narrative). Returns 404 if report is not published or belongs to another user.
- `GET /v1/insight/patterns`: Returns the student's active superpowers, confirmed bottlenecks, and past resolved patterns.

### Counselor Endpoints:
- `GET /v1/insight/counselor/reports`: Lists reports for students currently assigned to the authenticated counselor.
  - Query parameters: `student_id` (optional filter), `status` (e.g. `PENDING_COUNSELOR_REVIEW`, `ALL`), `unread_only` (boolean).
- `POST /v1/insight/counselor/reports/{report_id}/decision`:
  - Request body: `{"decision": "APPROVE"}` or `{"decision": "REJECT"}`.
  - Submitting `APPROVE` publishes the report to the student.
  - Submitting `REJECT` hides the report permanently from the student.

