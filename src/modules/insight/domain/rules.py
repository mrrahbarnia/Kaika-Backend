import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Literal, TypedDict
from uuid import UUID

from . import types
from .patterns import (
    ALL_PATTERNS,
    PATTERNS_BY_TYPE,
    PRE_EXAM_REVIEW_WINDOW_DAYS,
    EvaluationContext,
    PatternEvaluator,
    format_pre_exam_anchor_target_text,
    format_prescription_target_text,
    is_computational_subject,
)
from .tracker import (
    StudentHabitLedger,
    StudentPattern,
    StudentPrescription,
    classify_prescription_compliance,
    classify_prescription_outcome,
)
from .types import AcademicTrack, EvaluatedSignal

COMPUTATIONAL_BOTTLENECK_WEIGHTS: Mapping[types.PatternType, float] = {
    types.PatternType.SPEED_DEFICIT: 2.0,
    types.PatternType.EBBINGHAUS_DECAY: 1.0,
}

DESCRIPTIVE_BOTTLENECK_WEIGHTS: Mapping[types.PatternType, float] = {
    types.PatternType.EBBINGHAUS_DECAY: 2.0,
    types.PatternType.SPEED_DEFICIT: 1.0,
}


def get_bottleneck_discipline_weight(
    pattern_type: types.PatternType,
    subject_name: str | None,
) -> float:
    """Returns the priority weight for a bottleneck pattern based on subject discipline nature.

    In computational subjects (Math, Physics, etc.), test pace and speed deficit have higher priority.
    In descriptive/reading subjects (Biology, Chemistry, Humanities, etc.), Ebbinghaus retention has higher priority.
    """
    if is_computational_subject(subject_name):
        return COMPUTATIONAL_BOTTLENECK_WEIGHTS.get(pattern_type, 1.0)

    return DESCRIPTIVE_BOTTLENECK_WEIGHTS.get(pattern_type, 1.0)


def _resolve_follow_up_for_adaptation(
    follow_up: types.ClinicalFollowUpData,
) -> types.ClinicalFollowUpData:
    """Normalizes still-PENDING compliance on an UNRESOLVED follow-up from logged minutes."""
    if (
        follow_up.compliance_status is types.ComplianceStatus.PENDING
        and follow_up.outcome_status is types.OutcomeStatus.UNRESOLVED
    ):
        effective_compliance = classify_prescription_compliance(
            completed_minutes=follow_up.completed_minutes,
            target_minutes=follow_up.target_minutes,
        )
        return replace(follow_up, compliance_status=effective_compliance)

    return follow_up


def adapt_prescription_from_clinical_history(
    *,
    candidate: EvaluatedSignal,
    follow_up: types.ClinicalFollowUpData,
    subject_name: str | None,
) -> types.AdaptedPrescription:
    """
    Adapts a bottleneck candidate's headline, prescription, and dosage based on prior clinical history.

    Resolves still-PENDING compliance on UNRESOLVED follow-ups from logged minutes so
    in-flight/not-yet-superseded prescriptions trigger the proper pivot or micro-dosing
    strategy, then dispatches adaptation to the owning PatternEvaluator.
    """
    resolved_follow_up = _resolve_follow_up_for_adaptation(follow_up)
    evaluator = PATTERNS_BY_TYPE.get(candidate.pattern_type)
    if evaluator is not None:
        return evaluator.adapt(
            candidate=candidate,
            follow_up=resolved_follow_up,
            subject_name=subject_name,
        )

    return types.AdaptedPrescription(
        headline=candidate.headline,
        prescription_type=candidate.prescription_type,
        target_minutes=candidate.target_minutes,
        action_text=candidate.action_text,
        adaptation_reason="CONTINUATION",
    )


def curate_primary_bottlenecks_per_catalog(
    signals: Sequence[
        EvaluatedSignal
    ],  # All detected signals across catalogs for prior period
    *,
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    active_patterns_by_catalog: Mapping[
        types.CatalogId, types.PatternType
    ],  # Catalogs with active unresolved patterns
    unresolved_locks: Mapping[
        types.CatalogId, types.ClinicalContinuityLock
    ],  # Catalogs which had a prescription before but the outcome of it is unresolved
    suppressed_catalogs: set[types.CatalogId],  # Catalogs more than 80% accuracy
) -> list[EvaluatedSignal]:
    """Curates at most one primary bottleneck per catalog/subject.

    For each catalog:
    0. Clinical Continuity Lock: If an active unresolved prescription exists for this catalog,
       strictly lock onto that same pattern (even if other patterns have higher error rates).
    1. Active stickiness: If the student already has an active unresolved pattern for this catalog
       and that same pattern re-triggered in this exam, stick to it.
    2. Proportional Error Rate Ranking: Candidate bottleneck signals are compared by normalized error rate
       (symptom_errors / total_questions); the signal with strictly highest error density wins.
    3. Discipline tie-breaker: If error rates are tied, resolve based on subject nature
       (computational prioritizes SPEED_DEFICIT; descriptive prioritizes EBBINGHAUS_DECAY).
       If still tied, deterministically pick the first encountered.

    The curated primary bottlenecks across all subjects are returned sorted descending
    by computed error rate.
    """
    bottlenecks = [s for s in signals if s.category is types.InsightCategory.BOTTLENECK]
    if not bottlenecks:
        return []

    # Group candidate bottlenecks by catalog_id, excluding suppressed catalogs
    by_catalog: dict[types.CatalogId, list[EvaluatedSignal]] = {}
    for sig in bottlenecks:
        if sig.catalog_id in suppressed_catalogs or (
            sig.subject_id is not None and sig.subject_id in suppressed_catalogs
        ):
            continue

        by_catalog.setdefault(sig.catalog_id, []).append(sig)

    curated: list[EvaluatedSignal] = []

    for cat_id, candidates in by_catalog.items():
        cat_info = catalog_names.get(cat_id)
        if cat_info is None and candidates[0].subject_id is not None:
            cat_info = catalog_names.get(candidates[0].subject_id)
        subject_name = cat_info[0] if cat_info else None

        # Step 0: Clinical Continuity Lock (for UNRESOLVED prior prescriptions)
        if cat_id in unresolved_locks:
            lock = unresolved_locks[cat_id]
            locked_pattern = lock.pattern_type
            follow_up = lock.follow_up
            locked_match = next(
                (c for c in candidates if c.pattern_type is locked_pattern),
                None,
            )
            if locked_match is not None:
                resolved_follow_up = _resolve_follow_up_for_adaptation(follow_up)
                facts_dict: dict[types.DiagnosticKey, types.DiagnosticValue] = dict(
                    locked_match.diagnostic_facts
                )
                facts_dict["prior_prescription_type"] = (
                    resolved_follow_up.prior_prescription_type.value
                )
                facts_dict["prior_target_minutes"] = resolved_follow_up.target_minutes
                facts_dict["prior_completed_minutes"] = (
                    resolved_follow_up.completed_minutes
                )
                facts_dict["prior_compliance_status"] = (
                    resolved_follow_up.compliance_status.value
                )
                facts_dict["prior_outcome_status"] = (
                    resolved_follow_up.outcome_status.value
                )
                if resolved_follow_up.previous_error_rate is not None:
                    facts_dict["prior_error_rate"] = (
                        resolved_follow_up.previous_error_rate
                    )
                if resolved_follow_up.current_error_rate is not None:
                    facts_dict["current_error_rate"] = (
                        resolved_follow_up.current_error_rate
                    )

                adapted = adapt_prescription_from_clinical_history(
                    candidate=locked_match,
                    follow_up=resolved_follow_up,
                    subject_name=subject_name,
                )
                facts_dict["adaptation_reason"] = adapted.adaptation_reason
                if "prescribed_target_minutes" in facts_dict:
                    facts_dict["prescribed_target_minutes"] = adapted.target_minutes

                enhanced_match = replace(
                    locked_match,
                    headline=adapted.headline,
                    prescription_type=adapted.prescription_type,
                    target_minutes=adapted.target_minutes,
                    action_text=adapted.action_text,
                    diagnostic_facts=facts_dict,
                )
                curated.append(enhanced_match)
                continue

        if len(candidates) == 1:
            curated.append(candidates[0])
            continue

        # Step 1: Active Pattern Stickiness
        active_type = active_patterns_by_catalog.get(cat_id)
        if active_type is not None:
            active_match = next(
                (c for c in candidates if c.pattern_type is active_type),
                None,
            )
            if active_match is not None:
                curated.append(active_match)
                continue

        # Step 2: Active-Over-Improving Priority, Proportional Error Rate Ranking & Step 3: Discipline tie-breaker
        def candidate_sort_key(
            s: EvaluatedSignal, _subj: str | None = subject_name
        ) -> tuple[int, float, float]:
            is_still_active = (
                0
                if s.diagnostic_facts.get("intra_period_trend")
                == types.IntraPeriodTrend.IMPROVING.value
                else 1
            )
            rate = s.computed_error_rate
            weight = get_bottleneck_discipline_weight(s.pattern_type, _subj)

            return (is_still_active, rate, weight)

        best_candidate = max(candidates, key=candidate_sort_key)
        curated.append(best_candidate)

    # Sort all curated bottlenecks across catalogs descending by active status then computed error rate
    curated.sort(
        key=lambda s: (
            0
            if s.diagnostic_facts.get("intra_period_trend")
            == types.IntraPeriodTrend.IMPROVING.value
            else 1,
            s.computed_error_rate,
        ),
        reverse=True,
    )

    return curated


class _RolledUpHabitAccumulatorDict(TypedDict):
    planned_minutes: int
    actual_minutes: int
    unplanned_minutes: int
    study_minutes: int
    review_minutes: int
    video_minutes: int
    timed_question_minutes: int
    practice_question_minutes: int
    educational_question_minutes: int
    exam_question_minutes: int
    review_question_minutes: int
    question_blocks_executed_count: int
    pre_exam_review_minutes: int
    daily_review_minutes: dict[dt.date, int]
    daily_study_minutes: dict[dt.date, int]


class _RolledUpQuestionSummaryAccumulatorDict(TypedDict):
    total_executed_blocks: int
    reported_blocks_count: int
    relevant_attempted: int
    relevant_seconds: int
    total_attempted: int
    total_correct: int


def rollup_telemetry_to_subjects(
    habits: Sequence[types.HabitTelemetrySnapshot],
    question_summaries: Mapping[types.CatalogId, types.QuestionBlockTelemetrySummary],
    section_to_subject: Mapping[types.CatalogId, types.CatalogId],
) -> tuple[
    list[types.HabitTelemetrySnapshot],
    dict[types.CatalogId, types.QuestionBlockTelemetrySummary],
]:
    """Rolls up child SECTION telemetry snapshots & question summaries into parent SUBJECT totals.

    Each telemetry row is attributed to a single catalog_id (either a leaf SECTION or directly a SUBJECT),
    so mapping every non-null catalog_id via section_to_subject.get(cid, cid) aggregates child sections
    into their parent subject without double-counting direct subject rows.
    """
    habit_accum: dict[types.CatalogId, _RolledUpHabitAccumulatorDict] = {}
    for h in habits:
        if h.catalog_id is None:
            continue

        target_subject_id = section_to_subject.get(h.catalog_id, h.catalog_id)
        if target_subject_id not in habit_accum:
            daily_rev: dict[dt.date, int] = {}
            daily_stu: dict[dt.date, int] = {}
            new_entry: _RolledUpHabitAccumulatorDict = {
                "planned_minutes": 0,
                "actual_minutes": 0,
                "unplanned_minutes": 0,
                "study_minutes": 0,
                "review_minutes": 0,
                "video_minutes": 0,
                "timed_question_minutes": 0,
                "practice_question_minutes": 0,
                "educational_question_minutes": 0,
                "exam_question_minutes": 0,
                "review_question_minutes": 0,
                "question_blocks_executed_count": 0,
                "pre_exam_review_minutes": 0,
                "daily_review_minutes": daily_rev,
                "daily_study_minutes": daily_stu,
            }
            habit_accum[target_subject_id] = new_entry

        entry: _RolledUpHabitAccumulatorDict = habit_accum[target_subject_id]
        entry["planned_minutes"] += h.planned_minutes
        entry["actual_minutes"] += h.actual_minutes
        entry["unplanned_minutes"] += h.unplanned_minutes
        entry["study_minutes"] += h.study_minutes
        entry["review_minutes"] += h.review_minutes
        entry["video_minutes"] += h.video_minutes
        entry["timed_question_minutes"] += h.timed_question_minutes
        entry["practice_question_minutes"] += h.practice_question_minutes
        entry["educational_question_minutes"] += h.educational_question_minutes
        entry["exam_question_minutes"] += h.exam_question_minutes
        entry["review_question_minutes"] += h.review_question_minutes
        entry["question_blocks_executed_count"] += h.question_blocks_executed_count
        entry["pre_exam_review_minutes"] += h.pre_exam_review_minutes
        daily_review_minutes: dict[dt.date, int] = entry["daily_review_minutes"]
        for d, mins in h.daily_review_minutes.items():
            daily_review_minutes[d] = daily_review_minutes.get(d, 0) + mins
        daily_study_minutes: dict[dt.date, int] = entry["daily_study_minutes"]
        for d, mins in h.daily_study_minutes.items():
            daily_study_minutes[d] = daily_study_minutes.get(d, 0) + mins

    subject_habits: list[types.HabitTelemetrySnapshot] = [
        types.HabitTelemetrySnapshot(
            catalog_id=subj_id,
            planned_minutes=acc["planned_minutes"],
            actual_minutes=acc["actual_minutes"],
            unplanned_minutes=acc["unplanned_minutes"],
            study_minutes=acc["study_minutes"],
            review_minutes=acc["review_minutes"],
            video_minutes=acc["video_minutes"],
            timed_question_minutes=acc["timed_question_minutes"],
            practice_question_minutes=acc["practice_question_minutes"],
            educational_question_minutes=acc["educational_question_minutes"],
            exam_question_minutes=acc["exam_question_minutes"],
            review_question_minutes=acc["review_question_minutes"],
            question_blocks_executed_count=acc["question_blocks_executed_count"],
            pre_exam_review_minutes=acc["pre_exam_review_minutes"],
            daily_review_minutes=acc["daily_review_minutes"],
            daily_study_minutes=acc["daily_study_minutes"],
        )
        for subj_id, acc in habit_accum.items()
    ]

    summary_accum: dict[types.CatalogId, _RolledUpQuestionSummaryAccumulatorDict] = {}
    for cat_id, qs in question_summaries.items():
        target_subject_id = section_to_subject.get(cat_id, cat_id)
        if target_subject_id not in summary_accum:
            new_q_entry: _RolledUpQuestionSummaryAccumulatorDict = {
                "total_executed_blocks": 0,
                "reported_blocks_count": 0,
                "relevant_attempted": 0,
                "relevant_seconds": 0,
                "total_attempted": 0,
                "total_correct": 0,
            }
            summary_accum[target_subject_id] = new_q_entry

        q_entry: _RolledUpQuestionSummaryAccumulatorDict = summary_accum[
            target_subject_id
        ]

        q_entry["total_executed_blocks"] += qs.total_executed_blocks
        q_entry["reported_blocks_count"] += qs.reported_blocks_count
        q_entry["relevant_attempted"] += qs.relevant_attempted
        q_entry["relevant_seconds"] += qs.relevant_seconds
        q_entry["total_attempted"] += qs.total_attempted
        q_entry["total_correct"] += qs.total_correct

    subject_summaries: dict[types.CatalogId, types.QuestionBlockTelemetrySummary] = {
        subj_id: types.QuestionBlockTelemetrySummary(
            catalog_id=subj_id,
            total_executed_blocks=acc["total_executed_blocks"],
            reported_blocks_count=acc["reported_blocks_count"],
            relevant_attempted=acc["relevant_attempted"],
            relevant_seconds=acc["relevant_seconds"],
            total_attempted=acc["total_attempted"],
            total_correct=acc["total_correct"],
        )
        for subj_id, acc in summary_accum.items()
    }

    return subject_habits, subject_summaries


def rollup_date_catalog_minutes_to_subjects(
    minutes_by_date: Mapping[dt.date, Mapping[types.CatalogId, int]],
    section_to_subject: Mapping[types.CatalogId, types.CatalogId],
) -> dict[dt.date, dict[types.CatalogId, int]]:
    """Preserves exact leaf SECTION pre-exam review minutes while also rolling them up to parent SUBJECTs."""
    result: dict[dt.date, dict[types.CatalogId, int]] = {}
    for exam_date, cat_map in minutes_by_date.items():
        rolled: dict[types.CatalogId, int] = dict(cat_map)
        for cat_id, mins in cat_map.items():
            parent_id = section_to_subject.get(cat_id)
            if parent_id is not None and parent_id != cat_id:
                rolled[parent_id] = rolled.get(parent_id, 0) + mins
        result[exam_date] = rolled

    return result


def hydrate_subject_snapshots(
    exam_records: Iterable[
        tuple[
            str,
            types.ExamAnalysisId,
            Iterable[types.CompletedExamSubjectDict],
            dt.date,
        ]
    ],
) -> dict[types.CatalogId, list[types.ExamCatalogSnapshot]]:
    """Hydrates all exam subject snapshots grouped by SUBJECT catalog item preserving exam attribution."""
    snapshots: dict[types.CatalogId, list[types.ExamCatalogSnapshot]] = {}

    for record in exam_records:
        exam_title, exam_id, subjects, exam_date = record

        for s_dict in subjects:
            try:
                catalog_id = types.CatalogId(UUID(str(s_dict["subject_id"])))
            except (ValueError, TypeError):
                continue

            still_not_understood = sum(
                int(sec["solution_understanding_counts"].get("STILL_NOT_UNDERSTOOD", 0))
                for sec in s_dict["sections"]
            )
            snap = types.ExamCatalogSnapshot(
                catalog_id=catalog_id,
                total_questions=int(s_dict["total_questions"]),
                correct_count=int(s_dict["correct_count"]),
                wrong_count=int(s_dict["wrong_count"]),
                unanswered_count=int(s_dict["unanswered_count"]),
                reasons_count=s_dict["reasons_count"],
                exam_analysis_id=exam_id,
                exam_title=exam_title,
                exam_date=exam_date,
                catalog_scope=types.CatalogScope.SUBJECT,
                subject_id=catalog_id,
                still_not_understood_count=still_not_understood,
            )
            snapshots.setdefault(catalog_id, []).append(snap)

    return snapshots


def hydrate_section_snapshots(
    exam_records: Iterable[
        tuple[
            str,
            types.ExamAnalysisId,
            Iterable[types.CompletedExamSubjectDict],
            dt.date,
        ]
    ],
) -> dict[types.CatalogId, list[types.ExamCatalogSnapshot]]:
    """
    Hydrates exam snapshots grouped by leaf SECTION strictly for exams where that section was tested.

    Uses each analyzed subject's total_questions as the error-rate denominator so every section's
    error rate reflects its true weight on the parent subject. Tested sections with zero logged
    errors receive an explicit clean snapshot so intra-period improvement trajectories are accurate,
    while sections absent from an exam's tested_section_ids (e.g. divergent Maze vs Ghalamchi
    budgets) are omitted and never fabricated as clean exams.
    """
    snapshots: dict[types.CatalogId, list[types.ExamCatalogSnapshot]] = {}

    for exam_title, exam_id, subjects, exam_date in exam_records:
        for s_dict in subjects:
            try:
                subject_id = types.CatalogId(UUID(str(s_dict["subject_id"])))
            except (ValueError, TypeError):
                continue

            subject_total_q = int(s_dict["total_questions"])

            sections_by_id: dict[types.CatalogId, types.CompletedExamSectionDict] = {}
            for sec in s_dict["sections"]:
                try:
                    sec_id = types.CatalogId(UUID(str(sec["section_id"])))
                except (ValueError, TypeError):
                    continue
                sections_by_id[sec_id] = sec

            tested_ids_ordered: list[types.CatalogId] = []
            seen_tested: set[types.CatalogId] = set()
            for raw_sid in s_dict["tested_section_ids"]:
                try:
                    sid = types.CatalogId(UUID(str(raw_sid)))
                except (ValueError, TypeError):
                    continue
                if sid not in seen_tested:
                    seen_tested.add(sid)
                    tested_ids_ordered.append(sid)

            for sec_id in sections_by_id:
                if sec_id not in seen_tested:
                    seen_tested.add(sec_id)
                    tested_ids_ordered.append(sec_id)

            for section_id in tested_ids_ordered:
                sec_dict = sections_by_id.get(section_id)
                if sec_dict is not None:
                    wrong_count = int(sec_dict["wrong_count"])
                    unanswered_count = int(sec_dict["unanswered_count"])
                    reasons_count: types.ReasonsCountDict = sec_dict["reasons_count"]
                    still_not_understood = int(
                        sec_dict["solution_understanding_counts"].get(
                            "STILL_NOT_UNDERSTOOD", 0
                        )
                    )
                else:
                    wrong_count = 0
                    unanswered_count = 0
                    reasons_count = {}
                    still_not_understood = 0

                snap = types.ExamCatalogSnapshot(
                    catalog_id=section_id,
                    total_questions=subject_total_q,
                    correct_count=max(
                        0, subject_total_q - wrong_count - unanswered_count
                    ),
                    wrong_count=wrong_count,
                    unanswered_count=unanswered_count,
                    reasons_count=reasons_count,
                    exam_analysis_id=exam_id,
                    exam_title=exam_title,
                    exam_date=exam_date,
                    catalog_scope=types.CatalogScope.SECTION,
                    subject_id=subject_id,
                    still_not_understood_count=still_not_understood,
                )
                snapshots.setdefault(section_id, []).append(snap)

    return snapshots


def calculate_representative_weekly_study_volume(
    daily_study_minutes: Mapping[dt.date, int],
    total_study_minutes: int,
) -> tuple[int, bool, str | None]:
    """
    Calculates representative weekly study volume across the 14-day cycle.

    If daily telemetry is available, checks for meaningful variance between Week 1 (first 7 days)
    and Week 2 (second 7 days). If one week has less than 50% of the study volume of the other
    (or difference > 120 minutes), the normal/higher week is used as the baseline capacity,
    and a note is produced for counselor empathy grounding.
    """
    if not daily_study_minutes:
        return max(0, total_study_minutes // 2), False, None

    sorted_dates = sorted(daily_study_minutes.keys())
    first_date = sorted_dates[0]
    midpoint_date = first_date + dt.timedelta(days=7)

    week1_mins = sum(
        mins for d, mins in daily_study_minutes.items() if d < midpoint_date
    )
    week2_mins = sum(
        mins for d, mins in daily_study_minutes.items() if d >= midpoint_date
    )

    if (week1_mins <= 0) and (week2_mins <= 0):
        return 0, False, None

    max_week = max(week1_mins, week2_mins)
    min_week = min(week1_mins, week2_mins)
    diff = max_week - min_week

    # Meaningful difference: min week is less than 50% of max week, or difference > 120 minutes
    if (min_week < 0.5 * max_week) or diff > 120:
        weaker_label = "اول" if week1_mins < week2_mins else "دوم"
        active_label = "دوم" if week1_mins < week2_mins else "اول"
        note = (
            f"افت مطالعه در هفته {weaker_label} لحاظ شد و دوز برنامه بر مبنای توان هفتگی فعال شما "
            f"(هفته {active_label}) تنظیم گردید."
        )
        return max_week, True, note

    # Balanced weeks: standard arithmetic mean
    return (week1_mins + week2_mins) // 2, False, None


def evaluate_pattern_timeline(
    evaluator: PatternEvaluator,
    subject_snaps: Sequence[types.ExamCatalogSnapshot],
    *,
    habit: types.HabitTelemetrySnapshot | None,
    habit_summary: types.QuestionBlockTelemetrySummary | None,
    grade_ordinal: int | None,
    track_code: AcademicTrack | None,
    subject_name: str | None,
    subject_weekly_minutes: int = 0,
    weekly_variance_detected: bool = False,
    variance_note: str | None = None,
) -> EvaluatedSignal | None:
    """Evaluates a specific pattern against a chronological timeline of exam snapshots for a subject/topic.

    Iterates over exams in chronological order to:
    1. Determine whether the pattern triggered or if the student demonstrated clean performance.
    2. Categorize multi-exam stability (ISOLATED, PERSISTENT, FLUCTUATING) and intra-period trajectory:
       - IMPROVING: Triggered earlier in the period, but finished CLEAN on the latest exam
         (scales dosage to a 50% consolidation dose, rounded to 15-min increments with 30-min floor).
       - REGRESSING: Started clean earlier in the period, then triggered on the latest exam
         (retains latest triggered exam evidence and full remedial dosage).
       - VOLATILE: Triggered both before and after a clean exam across 3+ exams
         (retains latest triggered exam evidence and full remedial dosage).
       - STABLE: Consistent across the timeline (ISOLATED or PERSISTENT).
    """
    chronological_snaps = sorted(
        subject_snaps,
        key=lambda s: (s.exam_date, str(s.exam_analysis_id)),
    )

    triggered_exams: list[str] = []
    clean_exams: list[str] = []
    chronological_states: list[Literal["triggered", "clean"]] = []
    best_sig: EvaluatedSignal | None = None
    latest_triggered_sig: EvaluatedSignal | None = None

    for snap in chronological_snaps:
        # Build evaluation context binding the exam snapshot with student habits and benchmark criteria
        ctx = EvaluationContext(
            snapshot=snap,
            habit=habit,
            habit_summary=habit_summary,
            grade_ordinal=grade_ordinal,
            track_code=track_code,
            subject_name=subject_name,
            subject_weekly_minutes=subject_weekly_minutes,
            weekly_variance_detected=weekly_variance_detected,
            variance_note=variance_note,
        )
        outcome = evaluator.evaluate(ctx)
        exam_label = snap.exam_title or "آزمون"

        if outcome.signal is not None:
            latest_triggered_sig = outcome.signal
            chronological_states.append("triggered")
            # Retain the signal with the highest mark impact as peak evidence
            if best_sig is None or outcome.signal.mark_impact > best_sig.mark_impact:
                best_sig = outcome.signal
            if exam_label not in triggered_exams:
                triggered_exams.append(exam_label)

        elif outcome.is_clean:
            chronological_states.append("clean")
            # Record exams where the student explicitly satisfied clean criteria (e.g. adequate review/speed)
            if exam_label not in clean_exams:
                clean_exams.append(exam_label)

    # If the pattern never triggered in any exam along the timeline, no signal is emitted
    if best_sig is None:
        return None

    # Classify pattern stability and chronological trajectory across the multi-exam timeline
    if triggered_exams and clean_exams:
        stability = types.PatternStability.FLUCTUATING
        if chronological_states and chronological_states[-1] == "clean":
            intra_period_trend = types.IntraPeriodTrend.IMPROVING
        else:
            first_clean_idx = chronological_states.index("clean")
            triggered_before_clean = (
                "triggered" in chronological_states[:first_clean_idx]
            )
            if triggered_before_clean:
                intra_period_trend = types.IntraPeriodTrend.VOLATILE
            else:
                intra_period_trend = types.IntraPeriodTrend.REGRESSING

    elif len(triggered_exams) > 1:
        stability = types.PatternStability.PERSISTENT
        intra_period_trend = types.IntraPeriodTrend.STABLE

    else:
        stability = types.PatternStability.ISOLATED
        intra_period_trend = types.IntraPeriodTrend.STABLE

    representative_sig = (
        latest_triggered_sig
        if (
            intra_period_trend
            in (types.IntraPeriodTrend.REGRESSING, types.IntraPeriodTrend.VOLATILE)
            and latest_triggered_sig is not None
        )
        else best_sig
    )

    catalog_scope = chronological_snaps[0].catalog_scope
    subject_id = chronological_snaps[0].subject_id or chronological_snaps[0].catalog_id
    total_still_not_understood = sum(
        s.still_not_understood_count for s in chronological_snaps
    )

    facts_dict: types.DiagnosticFactsDict = dict(representative_sig.diagnostic_facts)
    facts_dict["intra_period_trend"] = intra_period_trend.value
    facts_dict["catalog_scope"] = catalog_scope.value
    facts_dict["error_rate"] = round(representative_sig.computed_error_rate, 4)
    facts_dict["total_questions"] = representative_sig.total_questions
    if total_still_not_understood > 0:
        facts_dict["still_not_understood_count"] = total_still_not_understood

    target_minutes = representative_sig.target_minutes
    action_text = representative_sig.action_text

    if intra_period_trend is types.IntraPeriodTrend.IMPROVING and target_minutes > 0:
        is_anchor = (
            representative_sig.prescription_type
            is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
        )
        # Anchor prescriptions are per-exam (30-90 min), so consolidation floors at 15 min
        # rather than the 30-min 2-week cumulative floor used by other prescription types.
        consolidation_floor = 15 if is_anchor else 30
        consolidation_minutes = max(
            consolidation_floor, int(round((target_minutes * 0.5) / 15.0) * 15)
        )
        format_target = (
            format_pre_exam_anchor_target_text
            if is_anchor
            else format_prescription_target_text
        )
        old_target_text = format_target(target_minutes)
        new_target_text = format_target(consolidation_minutes)
        if old_target_text in action_text:
            updated_action = action_text.replace(old_target_text, new_target_text)
        else:
            updated_action = f"{action_text} ({new_target_text})"
        action_text = f"تثبیت روند رو به بهبود اخیر: {updated_action}"
        target_minutes = consolidation_minutes
        if "prescribed_target_minutes" in facts_dict:
            facts_dict["prescribed_target_minutes"] = consolidation_minutes

    # Return the representative signal enriched with timeline stability, trajectory, and exam lists
    return replace(
        representative_sig,
        target_minutes=target_minutes,
        action_text=action_text,
        diagnostic_facts=facts_dict,
        stability=stability,
        triggered_exams=tuple(triggered_exams),
        clean_exams=tuple(clean_exams),
        catalog_scope=catalog_scope,
        subject_id=subject_id,
    )


def detect_pattern_signals(
    *,
    habits: list[types.HabitTelemetrySnapshot],
    snapshots: (
        Mapping[types.CatalogId, types.ExamCatalogSnapshot]
        | Mapping[types.CatalogId, Sequence[types.ExamCatalogSnapshot]]
    ),
    habit_summaries: Mapping[types.CatalogId, types.QuestionBlockTelemetrySummary],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    grade_ordinal: int | None = None,
    track_code: AcademicTrack | None = None,
) -> list[EvaluatedSignal]:
    """
    Evaluates learning behavior patterns across curriculum catalogs by correlating
    study telemetry habits with exam performance snapshots.

    For each catalog item (subject/topic):
    1. Normalizes single vs multi-exam snapshots into an exam timeline.
    2. Enriches context with block telemetry summaries and subject/track benchmarks.
    3. Executes all registered pattern evaluators over the exam timeline.
    4. Computes stability (ISOLATED, PERSISTENT, FLUCTUATING) based on multi-exam history.
    """
    detected_signals: list[EvaluatedSignal] = []

    # Index habit snapshots by catalog ID for fast O(1) lookup during evaluation.
    # Excludes global habit records that are not attributed to a specific catalog entity.
    habits_by_catalog: dict[types.CatalogId, types.HabitTelemetrySnapshot] = {
        h.catalog_id: h for h in habits if h.catalog_id is not None
    }

    # Union of all catalog IDs present across either exam performance or habit telemetry.
    evaluated_catalogs: set[types.CatalogId] = set(snapshots.keys()) | set(
        habits_by_catalog.keys()
    )

    for cat_id in evaluated_catalogs:
        h = habits_by_catalog.get(cat_id)
        raw_snaps = snapshots.get(cat_id)
        # All current pedagogical patterns require exam evidence (marks, percentages, or errors)
        # to ground the diagnosis; skip catalogs with no exam snapshots.
        if raw_snaps is None:
            continue

        # Normalize single-snapshot vs multi-exam timeline sequence into a uniform list
        subject_snaps: Sequence[types.ExamCatalogSnapshot] = (
            [raw_snaps]
            if isinstance(raw_snaps, types.ExamCatalogSnapshot)
            else list(raw_snaps)
        )
        if not subject_snaps:
            continue

        # Extract granular telemetry (e.g. block reporting counts and accuracy) and catalog metadata
        h_summary = habit_summaries.get(cat_id)
        cat_info = catalog_names.get(cat_id)
        if cat_info is None and subject_snaps[0].subject_id is not None:
            cat_info = catalog_names.get(subject_snaps[0].subject_id)
        subject_name = cat_info[0] if cat_info is not None else None

        total_study_mins = (
            (
                h.study_minutes
                + h.review_minutes
                + h.video_minutes
                + h.timed_question_minutes
                + h.practice_question_minutes
                + h.educational_question_minutes
                + h.exam_question_minutes
                + h.review_question_minutes
            )
            if h is not None
            else 0
        )
        daily_study: Mapping[dt.date, int] | dict[Any, Any] = (
            h.daily_study_minutes if h is not None else {}
        )
        subject_weekly_minutes, variance_detected, variance_note = (
            calculate_representative_weekly_study_volume(daily_study, total_study_mins)
        )

        # Run each registered pattern evaluator over the multi-exam timeline for this catalog
        for evaluator in ALL_PATTERNS:
            sig = evaluate_pattern_timeline(
                evaluator,
                subject_snaps,
                habit=h,
                habit_summary=h_summary,
                grade_ordinal=grade_ordinal,
                track_code=track_code,
                subject_name=subject_name,
                subject_weekly_minutes=subject_weekly_minutes,
                weekly_variance_detected=variance_detected,
                variance_note=variance_note,
            )
            if sig is not None:
                detected_signals.append(sig)

    return detected_signals


def build_report_sections(
    signals: Sequence[EvaluatedSignal],
    *,
    pattern_occurrences: Mapping[tuple[types.PatternType, types.CatalogId], int],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
) -> list[types.InsightReportSection]:
    sections: list[types.InsightReportSection] = []
    for idx, sig in enumerate(signals):
        chart = sig.chart
        evidence_metrics = types.EvidenceMetrics(
            student_value=chart.student_value,
            recommended_value=(
                chart.recommended_value if chart.recommended_value is not None else 0.0
            ),
            mark_impact=sig.mark_impact,
            stability=sig.stability,
            triggered_exams=sig.triggered_exams,
            clean_exams=sig.clean_exams,
            diagnostic_facts=sig.diagnostic_facts,
        )
        evidence = types.EvidenceCard(
            chart=chart,
            metrics=evidence_metrics,
        )

        pattern_key = (sig.pattern_type, sig.catalog_id)
        prior_occurrences = pattern_occurrences.get(pattern_key, 0)
        if prior_occurrences >= 1:
            confidence_level = types.ConfidenceLevel.CONFIRMED
            repetition_count = prior_occurrences + 1
        else:
            confidence_level = types.ConfidenceLevel.EMERGING
            repetition_count = 1

        recommendation = types.RecommendationCard(
            prescription_type=sig.prescription_type,
            confidence_level=confidence_level,
            repetition_count=repetition_count,
            action_text=sig.action_text,
            target_minutes=sig.target_minutes,
        )

        cat_info = catalog_names.get(sig.catalog_id)
        if cat_info is None and sig.subject_id is not None:
            cat_info = catalog_names.get(sig.subject_id)
        if cat_info is not None:
            subject_name, topic_name = cat_info
            if topic_name and topic_name != subject_name:
                headline = f"{sig.headline} در درس {subject_name} (مبحث {topic_name})"
            else:
                headline = f"{sig.headline} در درس {subject_name}"
        else:
            headline = sig.headline

        section_id = (
            f"section_sec_{sig.catalog_id}_{sig.pattern_type.value}"
            if sig.catalog_scope is types.CatalogScope.SECTION
            else f"section_{idx + 1}_{sig.pattern_type.value}"
        )
        subject_id = sig.subject_id or sig.catalog_id

        sections.append(
            types.InsightReportSection(
                section_id=section_id,
                category=sig.category,
                pattern_type=sig.pattern_type,
                catalog_id=sig.catalog_id,
                catalog_scope=sig.catalog_scope,
                subject_id=subject_id,
                headline=headline,
                narrative="",  # To be filled by synthesizer
                evidence=evidence,
                recommendation=recommendation,
            )
        )

    return sections


def assemble_structured_report(
    *,
    sections: Sequence[types.InsightReportSection],
    general_narrative: str,
    section_narratives: Mapping[str, str],
    has_habit_telemetry: bool,
    courses: Sequence[types.InsightCourseGroup] = (),
    course_overviews: Mapping[str, str] | None = None,
) -> types.StructuredReportPayload:
    final_sections: list[types.InsightReportSection] = []
    for sec in sections:
        sec_narrative = section_narratives.get(sec.section_id, sec.headline)
        final_sections.append(
            types.InsightReportSection(
                section_id=sec.section_id,
                category=sec.category,
                pattern_type=sec.pattern_type,
                catalog_id=sec.catalog_id,
                catalog_scope=sec.catalog_scope,
                subject_id=sec.subject_id or sec.catalog_id,
                headline=sec.headline,
                narrative=sec_narrative,
                evidence=sec.evidence,
                recommendation=sec.recommendation,
            )
        )

    sections_by_id = {s.section_id: s for s in final_sections}
    final_courses: list[types.InsightCourseGroup] = []
    for cg in courses:
        cg_id_str = str(cg.course_id)
        overview = (
            course_overviews.get(cg_id_str, cg.overview_narrative)
            if course_overviews is not None
            else cg.overview_narrative
        )
        child_sections = tuple(
            sections_by_id[s.section_id]
            for s in cg.sections
            if s.section_id in sections_by_id
        )
        final_courses.append(
            types.InsightCourseGroup(
                course_id=cg.course_id,
                course_name=cg.course_name,
                score_percentage=cg.score_percentage,
                overview_narrative=overview,
                sections=child_sections,
            )
        )

    superpowers_count = sum(
        1 for s in final_sections if s.category is types.InsightCategory.SUPERPOWER
    )
    bottlenecks_count = sum(
        1 for s in final_sections if s.category is types.InsightCategory.BOTTLENECK
    )
    milestones_count = sum(
        1
        for s in final_sections
        if s.category is types.InsightCategory.PRESCRIPTION_MILESTONE
    )
    masteries_count = sum(
        1
        for s in final_sections
        if s.category is types.InsightCategory.SUSTAINED_MASTERY
    )

    return types.StructuredReportPayload(
        general_narrative=general_narrative,
        summary=types.ReportSummaryPayload(
            total_superpowers=superpowers_count,
            total_bottlenecks=bottlenecks_count,
            has_habit_telemetry=has_habit_telemetry,
            total_milestones=milestones_count,
            total_masteries=masteries_count,
        ),
        sections=tuple(final_sections),
        courses=tuple(final_courses),
    )


def calculate_period_course_scores(
    exam_records: Sequence[
        tuple[
            str,
            types.ExamAnalysisId,
            Iterable[types.CompletedExamSubjectDict],
            dt.date,
        ]
    ],
) -> dict[types.CatalogId, float]:
    """Calculates the weighted Konkur score percentage for each parent subject/course across all exams in the period."""
    accum: dict[types.CatalogId, dict[str, float]] = {}

    for _, _, subjects, _ in exam_records:
        for s in subjects:
            try:
                subject_id = types.CatalogId(UUID(str(s["subject_id"])))
            except (ValueError, TypeError):
                continue

            total_q = float(s.get("total_questions", 0))
            score_pct = float(s.get("score_percentage", 0.0))

            entry = accum.setdefault(
                subject_id,
                {"weighted_sum": 0.0, "total_q": 0.0, "count": 0.0, "sum_pct": 0.0},
            )
            if total_q > 0:
                entry["weighted_sum"] += score_pct * total_q
                entry["total_q"] += total_q
            entry["sum_pct"] += score_pct
            entry["count"] += 1.0

    scores: dict[types.CatalogId, float] = {}
    for cat_id, data in accum.items():
        if data["total_q"] > 0:
            scores[cat_id] = round(data["weighted_sum"] / data["total_q"], 2)
        elif data["count"] > 0:
            scores[cat_id] = round(data["sum_pct"] / data["count"], 2)
        else:
            scores[cat_id] = 0.0

    return scores


def detect_sustained_mastery_courses(
    course_scores: Mapping[types.CatalogId, float],
    *,
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    habits: Sequence[types.HabitTelemetrySnapshot],
    habit_summaries: Mapping[types.CatalogId, types.QuestionBlockTelemetrySummary],
) -> dict[types.CatalogId, types.InsightReportSection]:
    """
    Identifies parent courses with score >= 80% and constructs SUSTAINED_MASTERY sections.

    Courses in sustained mastery do NOT receive any remedial prescriptions; the section celebrates
    their stability and displays telemetry evidence of the study habits that sustained it.
    """
    mastery_sections: dict[types.CatalogId, types.InsightReportSection] = {}

    for course_id, score in course_scores.items():
        if score < 80.0:
            continue

        cat_info = catalog_names.get(course_id)
        subject_name = cat_info[0] if cat_info else "این درس"

        habit = next((h for h in habits if h.catalog_id == course_id), None)
        study_minutes = habit.study_minutes if habit is not None else 0
        review_minutes = habit.review_minutes if habit is not None else 0
        video_minutes = habit.video_minutes if habit is not None else 0
        timed_question_minutes = (
            habit.timed_question_minutes if habit is not None else 0
        )
        practice_question_minutes = (
            habit.practice_question_minutes if habit is not None else 0
        )
        educational_question_minutes = (
            habit.educational_question_minutes if habit is not None else 0
        )
        exam_question_minutes = habit.exam_question_minutes if habit is not None else 0
        review_question_minutes = (
            habit.review_question_minutes if habit is not None else 0
        )
        total_study_minutes = (
            study_minutes
            + review_minutes
            + video_minutes
            + timed_question_minutes
            + practice_question_minutes
            + educational_question_minutes
            + exam_question_minutes
            + review_question_minutes
        )
        daily_study: Mapping[dt.date, int] = (
            habit.daily_study_minutes if habit is not None else {}
        )
        weekly_study_minutes, _, _ = calculate_representative_weekly_study_volume(
            daily_study, total_study_minutes
        )
        summary = habit_summaries.get(course_id)
        total_questions = summary.total_attempted if summary is not None else 0

        mastery_facts: types.DiagnosticFactsDict = {
            "catalog_scope": types.CatalogScope.SUBJECT.value,
            "accuracy_rate": score,
            "total_study_minutes": total_study_minutes,
            "weekly_study_minutes": weekly_study_minutes,
            "study_minutes": study_minutes,
            "review_minutes": review_minutes,
            "video_minutes": video_minutes,
            "timed_question_minutes": timed_question_minutes,
            "practice_question_minutes": practice_question_minutes,
            "educational_question_minutes": educational_question_minutes,
            "exam_question_minutes": exam_question_minutes,
            "review_question_minutes": review_question_minutes,
            "total_attempted_questions": total_questions,
        }

        section = types.InsightReportSection(
            section_id=f"sustained_mastery_{course_id}",
            category=types.InsightCategory.SUSTAINED_MASTERY,
            pattern_type=types.PatternType.WINNING_FORMULA,
            catalog_id=course_id,
            catalog_scope=types.CatalogScope.SUBJECT,
            subject_id=course_id,
            headline=f"تسلط و پایداری در نقطه مطلوب ({subject_name})",
            narrative="",
            evidence=types.EvidenceCard(
                chart=types.ChartPayload(
                    chart_type=types.ChartType.RATIO_COMPARISON,
                    student_value=score,
                    recommended_value=80.0,
                    unit="PERCENT",
                    labels=("درصد تراز شما در این درس", "مرز تسلط پایدار (۸۰٪)"),
                    data_points=(score, 80.0),
                ),
                metrics=types.EvidenceMetrics(
                    student_value=score,
                    recommended_value=80.0,
                    mark_impact=0.0,
                    stability=types.PatternStability.PERSISTENT,
                    triggered_exams=(),
                    clean_exams=(),
                    diagnostic_facts=mastery_facts,
                ),
                historical_comparison=f"حفظ عملکرد عالی با درصد {score:.1f}٪ در آزمون‌های دوره اخیر.",
            ),
            recommendation=types.RecommendationCard(
                prescription_type=None,
                confidence_level=types.ConfidenceLevel.CONFIRMED,
                repetition_count=1,
                action_text="حفظ ترکیب برنده و استمرار ریتم فعلی مطالعه",
                target_minutes=0,
            ),
        )
        mastery_sections[course_id] = section

    return mastery_sections


def resolve_prescription_follow_ups(
    ledger: StudentHabitLedger,
    *,
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    current_stats: Mapping[types.CatalogId, types.AggregatedCatalogExamStats],
) -> types.PrescriptionFollowUpResult:
    """
    Inspects recent evaluated prescriptions in the ledger to:
    1. Emit PRESCRIPTION_MILESTONE sections when adherence and outcome were positive (liberating the catalog).
    2. Enforce Clinical Continuity Lock when outcome was UNRESOLVED (locking the catalog to that pattern).

    Uses each prescription's frozen (baseline_error_count, baseline_error_rate) so multi-month
    deferred SECTION retests have exact prior error rates without a preceding-period exam query.
    """
    milestone_sections: list[types.InsightReportSection] = []
    unresolved_locks: dict[types.CatalogId, types.ClinicalContinuityLock] = {}

    sorted_prescriptions = sorted(
        ledger.prescriptions,
        key=lambda p: p.updated_at,
        reverse=True,
    )
    seen_catalogs: set[types.CatalogId] = set()

    for p in sorted_prescriptions:
        if p.target_catalog_id in seen_catalogs:
            continue

        if (
            p.compliance_status is types.ComplianceStatus.PENDING
            and p.outcome_status is types.OutcomeStatus.PENDING
        ):
            continue

        # Skip terminal NOT_EVALUATED prescriptions (cancelled, superseded, untested expired,
        # or 0-minute unearned improvements) before recording seen_catalogs so they never
        # shadow a real milestone or Clinical Continuity Lock for the same catalog.
        if p.outcome_status is types.OutcomeStatus.NOT_EVALUATED:
            continue

        seen_catalogs.add(p.target_catalog_id)
        pat = ledger.pattern_by_id(p.pattern_id)
        if pat is None:
            continue

        cat_info = catalog_names.get(p.target_catalog_id)
        if cat_info is None:
            cat_info = catalog_names.get(pat.subject_id)
        subject_name = cat_info[0] if cat_info else "این درس"
        topic_name = cat_info[1] if cat_info else None
        target_label = (
            f"{subject_name} ({topic_name})"
            if topic_name and topic_name != subject_name
            else subject_name
        )

        curr_stat = current_stats.get(p.target_catalog_id)
        prev_rate: float = p.baseline_error_rate
        curr_rate: float | None
        # TODO - Later when we add other patterns we have to extract related error rate for it.
        if p.prescription_type in (
            types.PrescriptionType.ADD_TIMED_TESTS,
            types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        ):
            curr_rate = curr_stat["poor_time_rate"] if curr_stat else None
        else:
            curr_rate = curr_stat["forgotten_rate"] if curr_stat else None

        follow_up = types.ClinicalFollowUpData(
            prior_prescription_type=p.prescription_type,
            target_minutes=p.target_minutes,
            completed_minutes=p.current_completed_minutes,
            compliance_status=p.compliance_status,
            outcome_status=p.outcome_status,
            previous_error_rate=prev_rate,
            current_error_rate=curr_rate,
        )

        is_compliance_complied = p.compliance_status in (
            types.ComplianceStatus.COMPLIED,
            types.ComplianceStatus.PARTIALLY_COMPLIED,
        )
        is_outcome_improved = p.outcome_status in (
            types.OutcomeStatus.IMPROVED,
            types.OutcomeStatus.PARTIALLY_IMPROVED,
        )

        if is_compliance_complied and is_outcome_improved:
            curr_val = round(curr_rate * 100.0, 1) if curr_rate is not None else 0.0
            prev_val = round(prev_rate * 100.0, 1)
            labels: tuple[str, ...] = ("نرخ خطای آزمون جدید", "نرخ خطای دوره قبل")
            data_points: tuple[float, ...] = (curr_val, prev_val)

            milestone_facts: types.DiagnosticFactsDict = {
                "catalog_scope": pat.catalog_scope.value,
                "prior_prescription_type": p.prescription_type.value,
                "prior_target_minutes": p.target_minutes,
                "prior_completed_minutes": p.current_completed_minutes,
                "prior_compliance_status": p.compliance_status.value,
                "prior_outcome_status": p.outcome_status.value,
                "prior_error_rate": prev_rate,
                "current_error_rate": curr_rate,
            }

            milestone_sec = types.InsightReportSection(
                section_id=f"milestone_{p.target_catalog_id}_{p.id}",
                category=types.InsightCategory.PRESCRIPTION_MILESTONE,
                pattern_type=pat.pattern_type,
                catalog_id=p.target_catalog_id,
                catalog_scope=pat.catalog_scope,
                subject_id=pat.subject_id,
                headline=f"دست‌آورد مهار خطا با اجرای نسخه مطالعاتی در {target_label}",
                narrative="",
                evidence=types.EvidenceCard(
                    chart=types.ChartPayload(
                        chart_type=types.ChartType.RATIO_COMPARISON,
                        student_value=curr_val,
                        recommended_value=0.0,
                        unit="PERCENT",
                        labels=labels,
                        data_points=data_points,
                    ),
                    metrics=types.EvidenceMetrics(
                        student_value=curr_val,
                        recommended_value=0.0,
                        mark_impact=0.0,
                        stability=types.PatternStability.PERSISTENT,
                        triggered_exams=(),
                        clean_exams=(),
                        diagnostic_facts=milestone_facts,
                    ),
                    historical_comparison=f"کاهش محسوس خطاها پس از اجرای {p.current_completed_minutes} دقیقه تمرین هدفمند.",
                ),
                recommendation=types.RecommendationCard(
                    prescription_type=None,
                    confidence_level=types.ConfidenceLevel.CONFIRMED,
                    repetition_count=1,
                    action_text="تثبیت تکنیک آموخته‌شده و انتقال به روتین دائم",
                    target_minutes=0,
                ),
            )
            milestone_sections.append(milestone_sec)
        elif p.outcome_status is types.OutcomeStatus.UNRESOLVED:
            unresolved_locks[p.target_catalog_id] = types.ClinicalContinuityLock(
                pattern_type=pat.pattern_type,
                follow_up=follow_up,
            )

    return types.PrescriptionFollowUpResult(
        milestone_sections=milestone_sections,
        unresolved_locks=unresolved_locks,
    )


def _format_wakeup_action_text(
    prescription_type: types.PrescriptionType,
    target_minutes: int,
) -> str:
    if prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW:
        anchor_target_text = format_pre_exam_anchor_target_text(target_minutes)
        return (
            f"لنگر انداختن مرور این مبحث در بازه ۴۸ ساعت پیش از آزمون آینده "
            f"({anchor_target_text})"
        )
    target_text = format_prescription_target_text(target_minutes)
    if prescription_type is types.PrescriptionType.ADD_TIMED_TESTS:
        return f"اجرای تست‌های زمان‌دار هدفمند در این مبحث پیش از آزمون آینده ({target_text})"
    if prescription_type is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE:
        return f"حل تست‌های آموزشی و تمرینی بدون فشار زمان برای رفع ضعف پایه‌ای این مبحث پیش از آزمون آینده ({target_text})"
    return (
        f"مرور هدفمند نکات و تست‌های نشان‌دار این مبحث پیش از آزمون آینده ({target_text})"
    )


def select_upcoming_section_bottlenecks(
    *,
    curated_section_signals: Sequence[EvaluatedSignal],
    subject_active_prescriptions: Mapping[
        types.CatalogId, types.PrescriptionType | None
    ],
    ledger: StudentHabitLedger,
    upcoming_context: types.UpcomingExamContext,
    suppressed_catalogs: set[types.CatalogId],
    unresolved_locks: Mapping[types.CatalogId, types.ClinicalContinuityLock],
    pattern_occurrences: Mapping[tuple[types.PatternType, types.CatalogId], int],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    max_active_per_subject: int = types.MAX_ACTIVE_REPEATING_SECTIONS_PER_SUBJECT,
) -> types.SectionSelectionResult:
    """Partitions Track 2 SECTION bottlenecks and wakes up dormant backlog debts for upcoming exams.

    Per SUBJECT:
    - Non-repeating newly detected SECTION bottlenecks go directly to DORMANT_BACKLOG (zero memory loss).
    - Repeating newly detected SECTION bottlenecks + eligible DORMANT_BACKLOG prescriptions whose
      section_id appears in the student's upcoming scheduled exam(s) are ranked descending by:
        (is_dual_provider_repeat, is_locked_or_woken, error_rate)
    - Top `max_active_per_subject` (default 2) per SUBJECT become ACTIVE report cards enriched with
      upcoming_exam_titles, is_backlog_wakeup, is_dual_provider_repeat, and shared_credit_with_subject.
    - Overflow newly detected signals (rank 3+) park in DORMANT_BACKLOG; overflow dormant items stay dormant.
    """
    current_detected_section_ids: set[types.CatalogId] = set()
    backlogged_signals: list[types.BackloggedSectionSignal] = []

    class _RepeatingCandidate(TypedDict):
        kind: Literal["new", "wakeup"]
        section_id: types.CatalogId
        subject_id: types.CatalogId
        upcoming_titles: tuple[str, ...]
        is_locked_or_woken: bool
        priority_error_rate: float
        signal: EvaluatedSignal | None
        prescription: StudentPrescription | None
        pattern: StudentPattern | None

    candidates_by_subject: dict[types.CatalogId, list[_RepeatingCandidate]] = {}

    for sig in curated_section_signals:
        subject_id = sig.subject_id or sig.catalog_id
        if sig.catalog_id in suppressed_catalogs or (subject_id in suppressed_catalogs):
            continue

        current_detected_section_ids.add(sig.catalog_id)
        upcoming_titles = upcoming_context.upcoming_exams_by_section.get(
            sig.catalog_id, ()
        )
        if not upcoming_titles:
            backlogged_signals.append(
                types.BackloggedSectionSignal(
                    signal=sig,
                    subject_id=subject_id,
                )
            )
            continue

        cand: _RepeatingCandidate = {
            "kind": "new",
            "section_id": sig.catalog_id,
            "subject_id": subject_id,
            "upcoming_titles": upcoming_titles,
            "is_locked_or_woken": sig.catalog_id in unresolved_locks,
            "priority_error_rate": sig.computed_error_rate,
            "signal": sig,
            "prescription": None,
            "pattern": None,
        }
        candidates_by_subject.setdefault(subject_id, []).append(cand)

    # Proactive Backlog Wake-Up: find eligible DORMANT_BACKLOG SECTION prescriptions entering upcoming exams
    sorted_prescriptions = sorted(
        ledger.prescriptions,
        key=lambda pr: pr.created_at,
        reverse=True,
    )
    seen_dormant_sections: set[types.CatalogId] = set()
    for p in sorted_prescriptions:
        if (
            p.activation_status
            is not types.PrescriptionActivationStatus.DORMANT_BACKLOG
            or p.compliance_status is not types.ComplianceStatus.PENDING
            or p.outcome_status is not types.OutcomeStatus.PENDING
        ):
            continue
        if (
            p.target_catalog_id in current_detected_section_ids
            or p.target_catalog_id in seen_dormant_sections
        ):
            continue

        pat = ledger.pattern_by_id(p.pattern_id)
        if pat is None or pat.catalog_scope is not types.CatalogScope.SECTION:
            continue
        if pat.status in (
            types.PatternStatus.RESOLVED,
            types.PatternStatus.DISMISSED,
        ):
            continue
        if (
            pat.catalog_id in suppressed_catalogs
            or pat.subject_id in suppressed_catalogs
        ):
            continue

        upcoming_titles = upcoming_context.upcoming_exams_by_section.get(
            p.target_catalog_id, ()
        )
        if not upcoming_titles:
            continue

        seen_dormant_sections.add(p.target_catalog_id)
        wakeup_cand: _RepeatingCandidate = {
            "kind": "wakeup",
            "section_id": p.target_catalog_id,
            "subject_id": pat.subject_id,
            "upcoming_titles": upcoming_titles,
            "is_locked_or_woken": True,
            "priority_error_rate": p.baseline_error_rate,
            "signal": None,
            "prescription": p,
            "pattern": pat,
        }
        candidates_by_subject.setdefault(pat.subject_id, []).append(wakeup_cand)

    active_sections: list[types.InsightReportSection] = []
    woken_ids: list[types.PrescriptionId] = []

    for subject_id in sorted(candidates_by_subject.keys(), key=str):
        cands = candidates_by_subject[subject_id]
        cands.sort(
            key=lambda c: (
                1 if len(c["upcoming_titles"]) >= 2 else 0,
                1 if c["is_locked_or_woken"] else 0,
                c["priority_error_rate"],
                str(c["section_id"]),
            ),
            reverse=True,
        )

        selected = cands[:max_active_per_subject]
        overflow = cands[max_active_per_subject:]

        for ov in overflow:
            if ov["kind"] == "new" and ov["signal"] is not None:
                backlogged_signals.append(
                    types.BackloggedSectionSignal(
                        signal=ov["signal"],
                        subject_id=subject_id,
                    )
                )

        subject_remedy = subject_active_prescriptions.get(subject_id)

        for sel in selected:
            is_dual_provider = len(sel["upcoming_titles"]) >= 2
            if sel["kind"] == "new" and sel["signal"] is not None:
                sig = sel["signal"]
                shared_credit = (
                    sig.prescription_type is not None
                    and subject_remedy is sig.prescription_type
                )
                enriched_facts: types.DiagnosticFactsDict = dict(sig.diagnostic_facts)
                enriched_facts["catalog_scope"] = types.CatalogScope.SECTION.value
                enriched_facts["upcoming_exam_titles"] = list(sel["upcoming_titles"])
                enriched_facts["is_backlog_wakeup"] = False
                enriched_facts["is_dual_provider_repeat"] = is_dual_provider
                enriched_facts["shared_credit_with_subject"] = shared_credit

                enriched_sig = replace(sig, diagnostic_facts=enriched_facts)
                built = build_report_sections(
                    [enriched_sig],
                    pattern_occurrences=pattern_occurrences,
                    catalog_names=catalog_names,
                )
                active_sections.extend(built)
            else:
                p_wake = sel["prescription"]
                pat_wake = sel["pattern"]
                if p_wake is None or pat_wake is None:
                    continue
                woken_ids.append(p_wake.id)

                shared_credit = subject_remedy is p_wake.prescription_type
                cat_info = catalog_names.get(p_wake.target_catalog_id)
                if cat_info is None:
                    cat_info = catalog_names.get(pat_wake.subject_id)
                subject_name = cat_info[0] if cat_info else "این درس"
                topic_name = cat_info[1] if cat_info else None
                if topic_name and topic_name != subject_name:
                    headline = (
                        f"یادآوری پیشگیرانه مبحث {topic_name} در درس {subject_name} "
                        "پیش از آزمون آینده"
                    )
                else:
                    headline = (
                        f"یادآوری پیشگیرانه در درس {subject_name} پیش از آزمون آینده"
                    )

                baseline_pct = round(p_wake.baseline_error_rate * 100.0, 1)
                wakeup_facts: types.DiagnosticFactsDict = {
                    "catalog_scope": types.CatalogScope.SECTION.value,
                    "error_rate": round(p_wake.baseline_error_rate, 4),
                    "prescribed_target_minutes": p_wake.target_minutes,
                    "upcoming_exam_titles": list(sel["upcoming_titles"]),
                    "is_backlog_wakeup": True,
                    "is_dual_provider_repeat": is_dual_provider,
                    "shared_credit_with_subject": shared_credit,
                }
                if pat_wake.pattern_type is types.PatternType.SPEED_DEFICIT:
                    wakeup_facts["time_management_errors"] = p_wake.baseline_error_count
                elif pat_wake.pattern_type is types.PatternType.EBBINGHAUS_DECAY:
                    wakeup_facts["forgotten_errors"] = p_wake.baseline_error_count

                confidence = (
                    types.ConfidenceLevel.CONFIRMED
                    if pat_wake.occurrences_count >= 2
                    else types.ConfidenceLevel.EMERGING
                )
                wakeup_section = types.InsightReportSection(
                    section_id=f"wakeup_sec_{p_wake.target_catalog_id}_{p_wake.id}",
                    category=types.InsightCategory.BOTTLENECK,
                    pattern_type=pat_wake.pattern_type,
                    catalog_id=p_wake.target_catalog_id,
                    catalog_scope=types.CatalogScope.SECTION,
                    subject_id=pat_wake.subject_id,
                    headline=headline,
                    narrative="",
                    evidence=types.EvidenceCard(
                        chart=types.ChartPayload(
                            chart_type=types.ChartType.RATIO_COMPARISON,
                            student_value=baseline_pct,
                            recommended_value=0.0,
                            unit="PERCENT",
                            labels=("نرخ خطای ثبت‌شده قبلی در این مبحث", "هدف مطلوب"),
                            data_points=(baseline_pct, 0.0),
                        ),
                        metrics=types.EvidenceMetrics(
                            student_value=baseline_pct,
                            recommended_value=0.0,
                            mark_impact=float(p_wake.baseline_error_count),
                            stability=types.PatternStability.ISOLATED,
                            triggered_exams=(),
                            clean_exams=(),
                            diagnostic_facts=wakeup_facts,
                        ),
                        historical_comparison=(
                            f"این مبحث با {p_wake.baseline_error_count} خطا در آزمون‌های قبلی "
                            "در فهرست پیگیری بود و اکنون دوباره در بودجه‌بندی آزمون پیشِ‌رو قرار گرفته است."
                        ),
                    ),
                    recommendation=types.RecommendationCard(
                        prescription_type=p_wake.prescription_type,
                        confidence_level=confidence,
                        repetition_count=pat_wake.occurrences_count,
                        action_text=_format_wakeup_action_text(
                            p_wake.prescription_type, p_wake.target_minutes
                        ),
                        target_minutes=p_wake.target_minutes,
                    ),
                )
                active_sections.append(wakeup_section)

    return types.SectionSelectionResult(
        active_sections=active_sections,
        backlogged_signals=backlogged_signals,
        woken_prescription_ids=tuple(woken_ids),
    )


def extract_report_section_baseline_metrics(
    section: types.InsightReportSection,
) -> tuple[int, float]:
    """Extracts (baseline_error_count, baseline_error_rate) from a bottleneck report section."""
    facts = section.evidence.metrics.diagnostic_facts
    time_err = facts.get("time_management_errors")
    forgotten_err = facts.get("forgotten_errors")
    if isinstance(time_err, int) and not isinstance(time_err, bool):
        error_count = max(0, time_err)
    elif isinstance(forgotten_err, int) and not isinstance(forgotten_err, bool):
        error_count = max(0, forgotten_err)
    else:
        error_count = max(0, round(section.evidence.metrics.mark_impact))

    raw_rate = facts.get("error_rate")
    if isinstance(raw_rate, (int, float)) and not isinstance(raw_rate, bool):
        error_rate = max(0.0, min(1.0, float(raw_rate)))
    else:
        raw_total = facts.get("total_questions")
        if (
            isinstance(raw_total, int)
            and not isinstance(raw_total, bool)
            and raw_total > 0
        ):
            error_rate = max(0.0, min(1.0, round(error_count / raw_total, 4)))
        else:
            error_rate = 0.0

    return error_count, error_rate


# TODO - I have to check these optional parameters later again.
def build_hierarchical_course_groups(
    *,
    sections: Sequence[types.InsightReportSection],
    course_scores: Mapping[types.CatalogId, float],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    catalog_to_parent_course: Mapping[types.CatalogId, types.CatalogId] | None = None,
) -> tuple[types.InsightCourseGroup, ...]:
    """
    Groups sections under their parent CourseGroup (SUBJECT) and applies the Silent Filter.

    Courses with zero active sections (neither Sustained Mastery, nor Milestone, nor Bottleneck)
    are completely omitted from the resulting tuple.
    """
    sections_by_course: dict[types.CatalogId, list[types.InsightReportSection]] = {}

    for sec in sections:
        if catalog_to_parent_course is not None:
            parent_id = catalog_to_parent_course.get(sec.catalog_id, sec.catalog_id)
        else:
            parent_id = sec.catalog_id

        sections_by_course.setdefault(parent_id, []).append(sec)

    def _section_order_key(sec: types.InsightReportSection) -> tuple[int, int]:
        if sec.category is types.InsightCategory.SUSTAINED_MASTERY:
            return (0, 0)
        if sec.category is types.InsightCategory.PRESCRIPTION_MILESTONE:
            return (1, 0 if sec.catalog_scope is types.CatalogScope.SUBJECT else 1)
        if sec.catalog_scope is types.CatalogScope.SUBJECT:
            return (2, 0)
        return (3, 0)

    course_groups: list[types.InsightCourseGroup] = []

    for course_id, course_sections in sections_by_course.items():
        cat_info = catalog_names.get(course_id)
        course_name = cat_info[0] if cat_info else "درس"
        score = course_scores.get(course_id)
        ordered_sections = sorted(course_sections, key=_section_order_key)

        course_groups.append(
            types.InsightCourseGroup(
                course_id=course_id,
                course_name=course_name,
                score_percentage=score,
                overview_narrative="",
                sections=tuple(ordered_sections),
            )
        )
    course_groups.sort(key=lambda cg: cg.course_name)

    return tuple(course_groups)


def evaluate_student_cadence(
    *,
    exam_analysis_count: int,
    has_habit_telemetry: bool,
) -> types.StudentCadenceAction:
    if exam_analysis_count >= 1:
        return types.StudentCadenceAction.GENERATE_REPORT

    if has_habit_telemetry:
        return types.StudentCadenceAction.SEND_NUDGE

    return types.StudentCadenceAction.SKIP_INACTIVE


def classify_block_telemetry(
    *,
    block_kind: types.TelemetryBlockKind,
    question_mode: types.TelemetryQuestionMode | None,
    duration_minutes: int,
) -> types.BlockTelemetryBreakdown:
    study_minutes = (
        duration_minutes if block_kind is types.TelemetryBlockKind.STUDY else 0
    )
    review_minutes = (
        duration_minutes if block_kind is types.TelemetryBlockKind.REVIEW else 0
    )
    video_minutes = (
        duration_minutes if block_kind is types.TelemetryBlockKind.VIDEO else 0
    )

    timed_question_minutes = 0
    practice_question_minutes = 0
    educational_question_minutes = 0
    exam_question_minutes = 0
    review_question_minutes = 0
    question_blocks_executed_count = 0

    if block_kind is types.TelemetryBlockKind.QUESTIONS:
        question_blocks_executed_count = 1
        if question_mode is types.TelemetryQuestionMode.TIMED:
            timed_question_minutes = duration_minutes
        elif question_mode is types.TelemetryQuestionMode.PRACTICE:
            practice_question_minutes = duration_minutes
        elif question_mode is types.TelemetryQuestionMode.EDUCATIONAL:
            educational_question_minutes = duration_minutes
        elif question_mode is types.TelemetryQuestionMode.EXAM:
            exam_question_minutes = duration_minutes
        elif question_mode is types.TelemetryQuestionMode.REVIEW:
            review_question_minutes = duration_minutes

    return types.BlockTelemetryBreakdown(
        study_minutes=study_minutes,
        review_minutes=review_minutes,
        video_minutes=video_minutes,
        timed_question_minutes=timed_question_minutes,
        practice_question_minutes=practice_question_minutes,
        educational_question_minutes=educational_question_minutes,
        exam_question_minutes=exam_question_minutes,
        review_question_minutes=review_question_minutes,
        question_blocks_executed_count=question_blocks_executed_count,
    )


def resolve_credited_prescription_type(
    *,
    block_kind: types.TelemetryBlockKind,
    question_mode: types.TelemetryQuestionMode | None,
) -> types.PrescriptionType | None:
    if block_kind is types.TelemetryBlockKind.QUESTIONS:
        if question_mode is types.TelemetryQuestionMode.TIMED:
            return types.PrescriptionType.ADD_TIMED_TESTS

        if (
            question_mode is types.TelemetryQuestionMode.EDUCATIONAL
            or question_mode is types.TelemetryQuestionMode.PRACTICE
        ):
            return types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE

        if question_mode is types.TelemetryQuestionMode.REVIEW:
            return types.PrescriptionType.INCREASE_REVIEW_DOSAGE

    if block_kind is types.TelemetryBlockKind.REVIEW:
        return types.PrescriptionType.INCREASE_REVIEW_DOSAGE

    return None


def normalize_exam_subjects(
    subjects: Iterable[types.ExamSubjectScoreInput],
) -> list[types.CompletedExamSubjectDict]:
    subjects_data: list[types.CompletedExamSubjectDict] = []
    for s in subjects:
        reasons_dict: types.ReasonsCountDict = {}
        for k, v in s.reasons_count.items():
            reason_key = (k.name if hasattr(k, "name") else str(k)).upper()
            if reason_key in types.ReasonsCountDict.__annotations__:
                reasons_dict[reason_key] = v  # type: ignore[literal-required]

        tested_section_ids: list[str] = [str(sid) for sid in s.tested_section_ids]

        sections_list: list[types.CompletedExamSectionDict] = []
        for sec in s.sections:
            sec_reasons: types.ReasonsCountDict = {}
            for sk, sv in sec.reasons_count.items():
                sec_reason_key = (sk.name if hasattr(sk, "name") else str(sk)).upper()
                if sec_reason_key in types.ReasonsCountDict.__annotations__:
                    sec_reasons[sec_reason_key] = sv  # type: ignore[literal-required]

            sec_understanding: types.SolutionUnderstandingCountsDict = {}
            for uk, uv in sec.solution_understanding_counts.items():
                u_key = (uk.name if hasattr(uk, "name") else str(uk)).upper()
                if u_key in types.SolutionUnderstandingCountsDict.__annotations__:
                    sec_understanding[u_key] = uv  # type: ignore[literal-required]

            sections_list.append(
                {
                    "section_id": str(sec.section_id),
                    "wrong_count": sec.wrong_count,
                    "unanswered_count": sec.unanswered_count,
                    "uncertain_correct_count": sec.uncertain_correct_count,
                    "reasons_count": sec_reasons,
                    "solution_understanding_counts": sec_understanding,
                }
            )

        subjects_data.append(
            {
                "subject_id": str(s.subject_id),
                "score_percentage": s.score_percentage,
                "total_questions": s.total_questions,
                "correct_count": s.correct_count,
                "wrong_count": s.wrong_count,
                "unanswered_count": s.unanswered_count,
                "reasons_count": reasons_dict,
                "tested_section_ids": tested_section_ids,
                "sections": sections_list,
            }
        )

    return subjects_data


def aggregate_catalog_exam_stats(
    exam_subjects_batch: Iterable[Iterable[types.CompletedExamSubjectDict]],
) -> dict[types.CatalogId, types.AggregatedCatalogExamStats]:
    """
    Aggregates question volume and reason counts across multiple exams in a period.

    Normalizes both SUBJECT and tested leaf SECTION breakdowns into a unified CatalogId mapping:
    - Each SUBJECT sums total_questions across exams containing that subject.
    - Each tested SECTION sums its parent subject's total_questions STRICTLY across exams
      where that section_id was in tested_section_ids (or had logged section errors).
      Tested sections with zero logged errors receive poor_time=0, forgotten=0 so outcome
      evaluation verifies genuine clinical cures without fabricating clean exams for
      divergent Maze/Ghalamchi budgets.
    """

    class _CatalogExamStatsAccumulatorDict(TypedDict):
        total: int
        poor_time: int
        forgotten: int

    accum: dict[types.CatalogId, _CatalogExamStatsAccumulatorDict] = {}

    for subjects in exam_subjects_batch:
        for s in subjects:
            subject_total_q = int(s["total_questions"])
            try:
                subject_id = types.CatalogId(UUID(str(s["subject_id"])))
            except (ValueError, TypeError):
                subject_id = None

            if subject_id is not None:
                stats = accum.setdefault(
                    subject_id,
                    {"total": 0, "poor_time": 0, "forgotten": 0},
                )
                stats["total"] += subject_total_q
                rc = s["reasons_count"]
                stats["poor_time"] += int(rc.get("POOR_TIME_MANAGEMENT", 0))
                stats["forgotten"] += int(rc.get("FORGOTTEN", 0))

            sections_by_id: dict[types.CatalogId, types.CompletedExamSectionDict] = {}
            for sec in s["sections"]:
                try:
                    sec_id = types.CatalogId(UUID(str(sec["section_id"])))
                except (ValueError, TypeError):
                    continue
                sections_by_id[sec_id] = sec

            tested_sec_ids: set[types.CatalogId] = set(sections_by_id.keys())
            for raw_sid in s["tested_section_ids"]:
                try:
                    tested_sec_ids.add(types.CatalogId(UUID(str(raw_sid))))
                except (ValueError, TypeError):
                    continue

            for section_id in tested_sec_ids:
                s_stats = accum.setdefault(
                    section_id,
                    {"total": 0, "poor_time": 0, "forgotten": 0},
                )
                s_stats["total"] += subject_total_q
                sec_dict = sections_by_id.get(section_id)
                if sec_dict is not None:
                    sec_rc = sec_dict["reasons_count"]
                    s_stats["poor_time"] += int(sec_rc.get("POOR_TIME_MANAGEMENT", 0))
                    s_stats["forgotten"] += int(sec_rc.get("FORGOTTEN", 0))

    result: dict[types.CatalogId, types.AggregatedCatalogExamStats] = {}
    for cat_id, data in accum.items():
        total_q = data["total"]
        pt = data["poor_time"]
        fg = data["forgotten"]
        pt_rate = round(pt / total_q, 4) if total_q > 0 else 0.0
        fg_rate = round(fg / total_q, 4) if total_q > 0 else 0.0
        result[cat_id] = types.AggregatedCatalogExamStats(
            total_questions=total_q,
            poor_time_count=pt,
            forgotten_count=fg,
            poor_time_rate=pt_rate,
            forgotten_rate=fg_rate,
        )

    return result


def _collect_unique_tested_dates_by_catalog(
    exams: Sequence[tuple[dt.date, tuple[types.CompletedExamSubjectDict, ...]]],
) -> dict[types.CatalogId, set[dt.date]]:
    """Maps every tested SUBJECT and SECTION catalog to its unique set of exam dates."""
    tested_dates: dict[types.CatalogId, set[dt.date]] = {}
    for ex_date, subjects_tuple in exams:
        for s in subjects_tuple:
            try:
                subject_id = types.CatalogId(UUID(str(s["subject_id"])))
                tested_dates.setdefault(subject_id, set()).add(ex_date)
            except (ValueError, TypeError):
                pass

            exam_tested_sections: set[types.CatalogId] = set()
            for raw_sid in s["tested_section_ids"]:
                try:
                    exam_tested_sections.add(types.CatalogId(UUID(str(raw_sid))))
                except (ValueError, TypeError):
                    pass

            for sec in s["sections"]:
                try:
                    exam_tested_sections.add(
                        types.CatalogId(UUID(str(sec["section_id"])))
                    )
                except (ValueError, TypeError):
                    pass

            for sec_id in exam_tested_sections:
                tested_dates.setdefault(sec_id, set()).add(ex_date)

    return tested_dates


def apply_period_clinical_outcomes(
    *,
    ledger: StudentHabitLedger,
    current_exams: Sequence[tuple[dt.date, Iterable[types.CompletedExamSubjectDict]]],
    anchor_review_minutes_by_date: Mapping[dt.date, Mapping[types.CatalogId, int]],
    evaluated_at: dt.datetime,
) -> bool:
    """
    Evaluates clinical outcomes and pattern resolution across the reporting period.

    Compares each pending prescription against its own frozen (baseline_error_count, baseline_error_rate)
    strictly across eligible post-creation exams testing its target_catalog_id (SUBJECT or SECTION):
    - Skips exams dated before the prescription existed (and applies a full 48h grace window of
      PRE_EXAM_REVIEW_WINDOW_DAYS for ANCHOR_PRE_EXAM_REVIEW).
    - Records ANCHOR_PRE_EXAM_REVIEW progress idempotently (high-water mark) using clamped
      averaging over unique eligible exam dates.
    - Finalizes any still-PENDING compliance once an eligible exam has tested the catalog, then
      closes clinical outcome immediately:
      * COMPLIED / PARTIALLY_COMPLIED -> IMPROVED, PARTIALLY_IMPROVED, or UNRESOLVED.
      * IGNORED + improved exam -> NOT_EVALUATED (prevents unearned clinical cure / zombies).
      * IGNORED + persistent/worsened exam -> UNRESOLVED (preserves Continuity Lock & micro-dosing).
    - Advances pattern consecutive_clean_count if the period has 0 errors for that symptom
      (2 clean periods = RESOLVED).
    """
    updated = False

    normalized_exams: list[
        tuple[dt.date, tuple[types.CompletedExamSubjectDict, ...]]
    ] = [(ex_date, tuple(subjects)) for ex_date, subjects in current_exams]

    if not normalized_exams:
        return False

    curr_stats = aggregate_catalog_exam_stats([subs for _, subs in normalized_exams])
    if not curr_stats:
        return False

    unique_tested_dates_by_catalog = _collect_unique_tested_dates_by_catalog(
        normalized_exams
    )
    min_exam_date = min(ex_date for ex_date, _ in normalized_exams)
    filtered_stats_cache: dict[
        dt.date,
        tuple[
            dict[types.CatalogId, types.AggregatedCatalogExamStats],  # eligible_stats
            dict[types.CatalogId, set[dt.date]],  # eligible_dates_map
        ],
    ] = {}

    # 1. Evaluate every pending prescription against its own frozen baseline
    for p in ledger.prescriptions:
        if p.outcome_status is not types.OutcomeStatus.PENDING:
            continue

        p_created_date = p.created_at.astimezone(types.TEHRAN).date()
        # ANCHOR_PRE_EXAM_REVIEW needs a full 48h window (2 calendar days) after creation
        # before an exam can fairly grade pre-exam anchoring; other prescriptions simply
        # exclude exams that took place before the prescription existed.
        min_eligible_date = (
            p_created_date + dt.timedelta(days=PRE_EXAM_REVIEW_WINDOW_DAYS)
            if p.prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
            else p_created_date
        )

        if min_eligible_date <= min_exam_date:
            # In this condition every exam in the current period is eligible for grading this prescription, so we can reuse the already-aggregated stats and unique tested dates.
            eligible_stats = curr_stats
            eligible_dates_map = unique_tested_dates_by_catalog
        else:
            cached = filtered_stats_cache.get(min_eligible_date)
            if cached is None:
                eligible_exams = [
                    item for item in normalized_exams if item[0] >= min_eligible_date
                ]
                if eligible_exams:
                    cached = (
                        aggregate_catalog_exam_stats(
                            [subs for _, subs in eligible_exams]
                        ),
                        _collect_unique_tested_dates_by_catalog(eligible_exams),
                    )
                else:
                    empty_stats: dict[
                        types.CatalogId, types.AggregatedCatalogExamStats
                    ] = {}
                    empty_dates: dict[types.CatalogId, set[dt.date]] = {}
                    cached = (empty_stats, empty_dates)
                filtered_stats_cache[min_eligible_date] = cached

            eligible_stats, eligible_dates_map = cached

        current = eligible_stats.get(p.target_catalog_id)
        if current is None:
            continue

        if p.prescription_type in (
            types.PrescriptionType.ADD_TIMED_TESTS,
            types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        ):
            curr_err_count = current["poor_time_count"]
            curr_err_rate = current["poor_time_rate"]
        # TODO: This part related to ebbinghaus decay, Later when we add other patterns we have to fix this part to be more generic.
        else:
            curr_err_count = current["forgotten_count"]
            curr_err_rate = current["forgotten_rate"]

        outcome = classify_prescription_outcome(
            previous_error_count=p.baseline_error_count,
            previous_error_rate=p.baseline_error_rate,
            current_error_count=curr_err_count,
            current_error_rate=curr_err_rate,
        )

        if (
            p.prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
            and p.compliance_status is types.ComplianceStatus.PENDING
        ):
            # Average clamped per-exam 48h minutes over UNIQUE eligible exam dates so
            # multiple exams on the same day never double-weight a single review session.
            unique_dates = eligible_dates_map.get(p.target_catalog_id, set())
            if unique_dates:
                exam_minutes_list: list[int] = [
                    min(
                        anchor_review_minutes_by_date.get(ed, {}).get(
                            p.target_catalog_id, 0
                        ),
                        p.target_minutes,
                    )
                    for ed in unique_dates
                ]
                rep_pre_exam_mins = round(
                    sum(exam_minutes_list) / len(exam_minutes_list)
                )
                # High-water mark update keeps repeated evaluations and retries idempotent.
                p.record_anchor_progress(rep_pre_exam_mins, evaluated_at)

        # An eligible post-creation exam has now tested this catalog, so finalize any still-PENDING
        # compliance before grading clinical outcome (prevents lingering PENDING compliance).
        if p.compliance_status is types.ComplianceStatus.PENDING:
            p.evaluate_compliance(evaluated_at)

        # Prevent unearned clinical cures on 0-minute IGNORED prescriptions while keeping
        # (IGNORED, UNRESOLVED) intact so Clinical Continuity Lock & MICRO_DOSING_RESTART work.
        if (
            p.compliance_status is types.ComplianceStatus.IGNORED
            and outcome is not types.OutcomeStatus.UNRESOLVED
        ):
            p.record_outcome(status=types.OutcomeStatus.NOT_EVALUATED, at=evaluated_at)
        else:
            p.record_outcome(status=outcome, at=evaluated_at)
        updated = True

    # 2. Update consecutive clean period counters for every tested catalog (SUBJECT & SECTION)
    for cat_id, current in curr_stats.items():
        if current["poor_time_count"] == 0:
            speed_pattern = ledger.patterns.get(
                (types.PatternType.SPEED_DEFICIT, cat_id)
            )
            if (
                speed_pattern is not None
                and speed_pattern.status is not types.PatternStatus.RESOLVED
            ):
                ledger.record_clean_period(
                    pattern_type=types.PatternType.SPEED_DEFICIT,
                    catalog_id=cat_id,
                    at=evaluated_at,
                )
                updated = True
        else:
            if ledger.reset_clean_count(
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=cat_id,
            ):
                updated = True

        if current["forgotten_count"] == 0:
            ebbinghaus_pattern = ledger.patterns.get(
                (types.PatternType.EBBINGHAUS_DECAY, cat_id)
            )
            if (
                ebbinghaus_pattern is not None
                and ebbinghaus_pattern.status is not types.PatternStatus.RESOLVED
            ):
                ledger.record_clean_period(
                    pattern_type=types.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=cat_id,
                    at=evaluated_at,
                )
                updated = True
        else:
            if ledger.reset_clean_count(
                pattern_type=types.PatternType.EBBINGHAUS_DECAY,
                catalog_id=cat_id,
            ):
                updated = True

    return updated
