import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any, Literal, TypedDict
from uuid import UUID

from . import types
from .patterns import (
    ALL_PATTERNS,
    EvaluationContext,
    PatternEvaluator,
    format_prescription_target_text,
    is_computational_subject,
)
from .tracker import StudentHabitLedger, classify_prescription_outcome
from .types import AcademicTrack, EvaluatedSignal

GRADE_12_KONKUR_WEIGHTS: dict[tuple[AcademicTrack | None, str], float] = {
    # Experimental Sciences (تجربی)
    ("experimental_sciences", "زیست"): 12.0,
    ("experimental_sciences", "شیمی"): 9.0,
    ("experimental_sciences", "فیزیک"): 7.0,
    ("experimental_sciences", "ریاضی"): 7.0,
    ("experimental_sciences", "زمین"): 1.0,
    # Mathematics (ریاضی)
    ("mathematics", "حسابان"): 12.0,
    ("mathematics", "ریاضی"): 12.0,
    ("mathematics", "هندسه"): 12.0,
    ("mathematics", "گسسته"): 12.0,
    ("mathematics", "فیزیک"): 9.0,
    ("mathematics", "شیمی"): 7.0,
    # Humanities (انسانی)
    ("humanities", "ادبیات"): 8.0,
    ("humanities", "فنون"): 8.0,
    ("humanities", "ریاضی"): 6.0,
    ("humanities", "عربی"): 5.0,
    ("humanities", "جامعه"): 5.0,
    ("humanities", "فلسفه"): 5.0,
    ("humanities", "منطق"): 5.0,
    ("humanities", "تاریخ"): 5.0,
    ("humanities", "جغرافیا"): 5.0,
    ("humanities", "اقتصاد"): 2.0,
    ("humanities", "روان"): 2.0,
}


def get_subject_konkur_weight(
    subject_name: str | None,
    grade_ordinal: int | None,
    track_code: AcademicTrack | None,
) -> float:
    """Returns Konkur coefficient for Grade 12 students; returns 1.0 for Grades 10 and 11."""
    if grade_ordinal != 12 or not subject_name:
        return 1.0

    normalized = subject_name.strip().lower()
    for (t, kw), weight in GRADE_12_KONKUR_WEIGHTS.items():
        if (t is None or t == track_code) and kw in normalized:
            return weight

    return 1.0


def get_signal_error_frequency(sig: EvaluatedSignal) -> int:
    """Extracts the underlying error question frequency from an evaluated signal's diagnostics."""
    return sig.error_frequency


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


def adapt_prescription_from_clinical_history(
    *,
    candidate: EvaluatedSignal,
    follow_up: types.ClinicalFollowUpData,
    subject_name: str | None,
) -> types.AdaptedPrescription:
    """
    Adapts a bottleneck candidate's prescription and dosage based on prior clinical history.

    Counselor Decision Matrix:
    1. Tactical Pivot (COMPLIED or PARTIALLY_COMPLIED with UNRESOLVED outcome):
       - SPEED_DEFICIT:
         * Prior was ADD_TIMED_TESTS -> Pivot to STRENGTHEN_FOUNDATIONAL_PRACTICE.
           Speed comes from mastery; pushing stopwatch practice without conceptual fluency causes frustration.
         * Prior was STRENGTHEN_FOUNDATIONAL_PRACTICE -> Keep foundational practice, maintain dosage,
           and adjust action focus to mental math / calculation fluency (computational) or option-elimination
           and exam traps analysis (descriptive).
       - EBBINGHAUS_DECAY:
         * Prior was INCREASE_REVIEW_DOSAGE -> Pivot to ANCHOR_PRE_EXAM_REVIEW with active question units
           (moving review into 48-72h window before exams to avoid temporal decay).
         * Prior was ANCHOR_PRE_EXAM_REVIEW -> Active Retrieval via Review Question Mode (solving test units
           and marked questions instead of passive re-reading, which Kaika can track via question blocks).
    2. Micro-Dosing & Empathy (IGNORED with UNRESOLVED outcome):
       - If the student was unable to complete the prescription (0 minutes logged), cut target dosage in half
         (with a floor of 15 minutes across the 2-week cycle) and provide an empathetic, low-friction, guilt-free
         restart action text.
    3. Fallback:
       - Maintain candidate's evaluated prescription with CONTINUATION reason.
    """
    prior_type = follow_up.prior_prescription_type
    prior_compliance = follow_up.compliance_status
    prior_outcome = follow_up.outcome_status
    is_computational = is_computational_subject(subject_name)

    # 1. Tactical Pivot (Complied or Partially Complied with Unresolved Outcome)
    if (
        prior_compliance
        in (types.ComplianceStatus.COMPLIED, types.ComplianceStatus.PARTIALLY_COMPLIED)
        and prior_outcome is types.OutcomeStatus.UNRESOLVED
    ):
        if candidate.pattern_type is types.PatternType.SPEED_DEFICIT:
            if prior_type is types.PrescriptionType.ADD_TIMED_TESTS:
                action_text = (
                    "تغییر استراتژی به تمرین آموزشی بدون زمان: تسلط بر تیپ‌بندی و افزایش دقت و روان‌سازی محاسبات"
                    if is_computational
                    else "تغییر استراتژی به تست‌زنی آموزشی بدون زمان: تحلیل عمیق صورت سوال، شناسایی دام‌ها و روان‌سازی گزینه‌ها"
                )
                return types.AdaptedPrescription(
                    prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                    target_minutes=candidate.target_minutes,
                    action_text=action_text,
                    adaptation_reason="PIVOT_TIMED_TO_FOUNDATION",
                )

            elif prior_type is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE:
                action_text = (
                    "استمرار تمرین مفهومی با تمرکز اختصاصی بر روان‌سازی محاسبات ذهنی و دسته‌بندی تیپ سوالات دشوار"
                    if is_computational
                    else "استمرار تمرین مفهومی با تمرکز بر ریشه‌یابی دام‌های پرتکرار آزمون و تقویت تکنیک رد گزینه"
                )
                return types.AdaptedPrescription(
                    prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                    target_minutes=candidate.target_minutes,
                    action_text=action_text,
                    adaptation_reason="MAINTAIN_FOUNDATION_DEEPEN_FOCUS",
                )

        elif candidate.pattern_type is types.PatternType.EBBINGHAUS_DECAY:
            if prior_type is types.PrescriptionType.INCREASE_REVIEW_DOSAGE:
                action_text = "تغییر استراتژی: لنگر انداختن واحدهای مرور به بازه ۴۸ تا ۷۲ ساعت پیش از آزمون با اولویت حل مجدد تست‌های نشان‌دار"
                return types.AdaptedPrescription(
                    prescription_type=types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=candidate.target_minutes,
                    action_text=action_text,
                    adaptation_reason="PIVOT_DOSAGE_TO_PRE_EXAM_QUESTION_REVIEW",
                )

            elif prior_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW:
                action_text = "تبدیل مرور به حل فعال تست: اختصاص واحدهای مروری پیش از آزمون به تست‌زنی بازپخش و سوالات علامت‌دار (به جای روخوانی متن)"
                return types.AdaptedPrescription(
                    prescription_type=types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=candidate.target_minutes,
                    action_text=action_text,
                    adaptation_reason="PIVOT_PASSIVE_TO_ACTIVE_QUESTION_REVIEW",
                )

    # 2. Micro-Dosing & Empathy (Ignored with Unresolved Outcome)
    elif (
        prior_compliance is types.ComplianceStatus.IGNORED
        and prior_outcome is types.OutcomeStatus.UNRESOLVED
    ):
        micro_minutes = max(15, round(candidate.target_minutes * 0.5))
        if prior_type is types.PrescriptionType.ADD_TIMED_TESTS:
            action_text = f"شروع دوباره با گام‌های سبک و بدون فشار: روزانه فقط ۱۰ دقیقه تمرین زمان‌دار ({micro_minutes} دقیقه در دو هفته)"
        elif prior_type is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE:
            action_text = f"همراهی دوباره با گام‌های کوچک و دست‌یافتنی: حل چند تست آموزشی در روز ({micro_minutes} دقیقه در دو هفته)"
        else:
            action_text = f"بازگشت آرام به ریتم مطالعه: مرور سبک ۱۰ دقیقه‌ای با حل تست‌های برگزیده ({micro_minutes} دقیقه در دو هفته)"

        return types.AdaptedPrescription(
            prescription_type=prior_type,
            target_minutes=micro_minutes,
            action_text=action_text,
            adaptation_reason="MICRO_DOSING_RESTART",
        )

    # 3. Fallback
    return types.AdaptedPrescription(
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
        types.CatalogId, tuple[types.PatternType, types.ClinicalFollowUpData]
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
        if sig.catalog_id in suppressed_catalogs:
            continue

        by_catalog.setdefault(sig.catalog_id, []).append(sig)

    curated: list[EvaluatedSignal] = []

    for cat_id, candidates in by_catalog.items():
        cat_info = catalog_names.get(cat_id)
        subject_name = cat_info[0] if cat_info else None

        # Step 0: Clinical Continuity Lock (for UNRESOLVED prior prescriptions)
        if cat_id in unresolved_locks:
            locked_pattern, follow_up = unresolved_locks[cat_id]
            locked_match = next(
                (c for c in candidates if c.pattern_type is locked_pattern),
                None,
            )
            if locked_match is not None:
                facts_dict: dict[types.DiagnosticKey, types.DiagnosticValue] = dict(
                    locked_match.diagnostic_facts
                )
                facts_dict["prior_prescription_type"] = (
                    follow_up.prior_prescription_type.value
                )
                facts_dict["prior_target_minutes"] = follow_up.target_minutes
                facts_dict["prior_completed_minutes"] = follow_up.completed_minutes
                facts_dict["prior_compliance_status"] = (
                    follow_up.compliance_status.value
                )
                facts_dict["prior_outcome_status"] = follow_up.outcome_status.value
                if follow_up.previous_error_rate is not None:
                    facts_dict["prior_error_rate"] = follow_up.previous_error_rate
                if follow_up.current_error_rate is not None:
                    facts_dict["current_error_rate"] = follow_up.current_error_rate

                adapted = adapt_prescription_from_clinical_history(
                    candidate=locked_match,
                    follow_up=follow_up,
                    subject_name=subject_name,
                )
                facts_dict["adaptation_reason"] = adapted.adaptation_reason

                enhanced_match = replace(
                    locked_match,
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


def hydrate_catalog_snapshots(
    exam_records: Iterable[
        tuple[
            str,
            types.ExamAnalysisId,
            Iterable[types.CompletedExamSubjectDict],
            dt.date,
        ]
    ],
) -> dict[types.CatalogId, list[types.ExamSubjectSnapshot]]:
    """Hydrates all exam subject snapshots grouped by catalog item preserving exam attribution."""
    snapshots: dict[types.CatalogId, list[types.ExamSubjectSnapshot]] = {}

    for record in exam_records:
        exam_title, exam_id, subjects, exam_date = record

        for s_dict in subjects:
            try:
                catalog_id = types.CatalogId(UUID(str(s_dict["subject_id"])))
            except (ValueError, TypeError):
                continue

            accuracy_rate = round(float(s_dict["score_percentage"]) / 100.0, 4)
            snap = types.ExamSubjectSnapshot(
                catalog_id=catalog_id,
                total_questions=int(s_dict["total_questions"]),
                correct_count=int(s_dict["correct_count"]),
                wrong_count=int(s_dict["wrong_count"]),
                unanswered_count=int(s_dict["unanswered_count"]),
                accuracy_rate=accuracy_rate,
                reasons_count=s_dict["reasons_count"],
                exam_analysis_id=exam_id,
                exam_title=exam_title,
                exam_date=exam_date,
            )
            snapshots.setdefault(catalog_id, []).append(snap)

    return snapshots


def calculate_representative_weekly_study_volume(
    daily_study_minutes: Mapping[dt.date, int],
    total_study_minutes: int = 0,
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
    subject_snaps: Sequence[types.ExamSubjectSnapshot],
    *,
    habit: types.HabitTelemetrySnapshot | None,
    habit_summary: types.QuestionBlockTelemetrySummary | None,
    grade_ordinal: int | None,
    track_code: AcademicTrack | None,
    subject_name: str | None,
    pending_prescriptions: Sequence[types.PrescriptionType] = (),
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
            pending_prescriptions=pending_prescriptions,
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

    facts_dict: types.DiagnosticFactsDict = dict(representative_sig.diagnostic_facts)
    facts_dict["intra_period_trend"] = intra_period_trend.value

    target_minutes = representative_sig.target_minutes
    action_text = representative_sig.action_text

    if intra_period_trend is types.IntraPeriodTrend.IMPROVING and target_minutes > 0:
        consolidation_minutes = max(30, int(round((target_minutes * 0.5) / 15.0) * 15))
        old_target_text = format_prescription_target_text(target_minutes)
        new_target_text = format_prescription_target_text(consolidation_minutes)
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
    )


def evaluate_signals(
    *,
    habits: list[types.HabitTelemetrySnapshot],
    snapshots: (
        Mapping[types.CatalogId, types.ExamSubjectSnapshot]
        | Mapping[types.CatalogId, Sequence[types.ExamSubjectSnapshot]]
    ),
    habit_summaries: Mapping[types.CatalogId, types.QuestionBlockTelemetrySummary],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    pending_prescriptions_by_catalog: Mapping[
        types.CatalogId, Sequence[types.PrescriptionType]
    ],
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
        subject_snaps: Sequence[types.ExamSubjectSnapshot] = (
            [raw_snaps]
            if isinstance(raw_snaps, types.ExamSubjectSnapshot)
            else list(raw_snaps)
        )
        if not subject_snaps:
            continue

        # Extract granular telemetry (e.g. block reporting counts and accuracy) and catalog metadata
        h_summary = habit_summaries.get(cat_id)
        cat_info = catalog_names.get(cat_id)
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

        cat_pending_prescriptions = pending_prescriptions_by_catalog.get(cat_id, ())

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
                pending_prescriptions=cat_pending_prescriptions,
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
        if cat_info is not None:
            subject_name, topic_name = cat_info
            if topic_name and topic_name != subject_name:
                headline = f"{sig.headline} در درس {subject_name} (مبحث {topic_name})"
            else:
                headline = f"{sig.headline} در درس {subject_name}"
        else:
            headline = sig.headline

        sections.append(
            types.InsightReportSection(
                section_id=f"section_{idx + 1}_{sig.pattern_type.value}",
                category=sig.category,
                pattern_type=sig.pattern_type,
                catalog_id=sig.catalog_id,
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


def detect_sustained_mastery_sections(
    course_scores: Mapping[types.CatalogId, float],
    *,
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    habits: Sequence[types.HabitTelemetrySnapshot] = (),
    habit_summaries: (
        Mapping[types.CatalogId, types.QuestionBlockTelemetrySummary] | None
    ) = None,
) -> dict[types.CatalogId, types.InsightReportSection]:
    """Identifies parent courses with score >= 80% and constructs SUSTAINED_MASTERY sections.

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
        summary = habit_summaries.get(course_id) if habit_summaries else None
        total_questions = summary.total_attempted if summary is not None else 0

        mastery_facts: types.DiagnosticFactsDict = {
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


def extract_stateful_prescription_signals(
    ledger: StudentHabitLedger,
    *,
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    baseline_stats: Mapping[types.CatalogId, types.AggregatedCatalogExamStats],
    current_stats: Mapping[types.CatalogId, types.AggregatedCatalogExamStats],
) -> tuple[
    list[types.InsightReportSection],  # Milestone sections
    dict[
        types.CatalogId, tuple[types.PatternType, types.ClinicalFollowUpData]
    ],  # Unresolved for clinical continuity
]:
    """
    Inspects recent evaluated prescriptions in the ledger to:
    1. Emit PRESCRIPTION_MILESTONE sections when adherence and outcome were positive (liberating the catalog).
    2. Enforce Clinical Continuity Lock when outcome was UNRESOLVED (locking the catalog to that pattern).
    """
    milestone_sections: list[types.InsightReportSection] = []
    unresolved_locks: dict[
        types.CatalogId, tuple[types.PatternType, types.ClinicalFollowUpData]
    ] = {}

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

        seen_catalogs.add(p.target_catalog_id)
        pat = next(
            (pt for pt in ledger.patterns.values() if pt.id == p.pattern_id), None
        )
        if pat is None:
            continue

        cat_info = catalog_names.get(p.target_catalog_id)
        subject_name = cat_info[0] if cat_info else "این درس"
        topic_name = cat_info[1] if cat_info else None
        target_label = (
            f"{subject_name} ({topic_name})"
            if topic_name and topic_name != subject_name
            else subject_name
        )

        prev_stat = baseline_stats.get(p.target_catalog_id)
        curr_stat = current_stats.get(p.target_catalog_id)

        prev_rate = None
        curr_rate = None
        prev_errors = None
        curr_errors = None
        # TODO - Later when we add other patterns we have to extract related erros count and rate for it.
        if p.prescription_type in (
            types.PrescriptionType.ADD_TIMED_TESTS,
            types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        ):
            prev_rate = prev_stat["poor_time_rate"] if prev_stat else None
            curr_rate = curr_stat["poor_time_rate"] if curr_stat else None
            prev_errors = prev_stat["poor_time_count"] if prev_stat else None
            curr_errors = curr_stat["poor_time_count"] if curr_stat else None
        else:
            prev_rate = prev_stat["forgotten_rate"] if prev_stat else None
            curr_rate = curr_stat["forgotten_rate"] if curr_stat else None
            prev_errors = prev_stat["forgotten_count"] if prev_stat else None
            curr_errors = curr_stat["forgotten_count"] if curr_stat else None

        follow_up = types.ClinicalFollowUpData(
            prior_prescription_type=p.prescription_type,
            target_minutes=p.target_minutes,
            completed_minutes=p.current_completed_minutes,
            compliance_status=p.compliance_status,
            outcome_status=p.outcome_status,
            previous_errors_count=prev_errors,
            current_errors_count=curr_errors,
            previous_error_rate=prev_rate,
            current_error_rate=curr_rate,
        )

        is_complied = p.compliance_status in (
            types.ComplianceStatus.COMPLIED,
            types.ComplianceStatus.PARTIALLY_COMPLIED,
        )
        is_improved = p.outcome_status in (
            types.OutcomeStatus.IMPROVED,
            types.OutcomeStatus.PARTIALLY_IMPROVED,
        )

        if is_complied and is_improved:
            curr_val = round(curr_rate * 100.0, 1) if curr_rate is not None else 0.0
            labels: tuple[str, ...]
            data_points: tuple[float, ...]
            if prev_rate is not None:
                prev_val = round(prev_rate * 100.0, 1)
                labels = ("نرخ خطای آزمون جدید", "نرخ خطای دوره قبل")
                data_points = (curr_val, prev_val)
            else:
                labels = ("نرخ خطای آزمون جدید",)
                data_points = (curr_val,)

            milestone_sec = types.InsightReportSection(
                section_id=f"milestone_{p.target_catalog_id}_{p.id}",
                category=types.InsightCategory.PRESCRIPTION_MILESTONE,
                pattern_type=pat.pattern_type,
                catalog_id=p.target_catalog_id,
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
                        diagnostic_facts={
                            "prior_prescription_type": p.prescription_type.value,
                            "prior_target_minutes": p.target_minutes,
                            "prior_completed_minutes": p.current_completed_minutes,
                            "prior_compliance_status": p.compliance_status.value,
                            "prior_outcome_status": p.outcome_status.value,
                            "prior_error_rate": prev_rate,
                            "current_error_rate": curr_rate,
                        },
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
            unresolved_locks[p.target_catalog_id] = (pat.pattern_type, follow_up)

    return milestone_sections, unresolved_locks


def build_hierarchical_course_groups(
    *,
    sections: Sequence[types.InsightReportSection],
    course_scores: Mapping[types.CatalogId, float],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    catalog_to_parent_course: Mapping[types.CatalogId, types.CatalogId] | None = None,
) -> tuple[types.InsightCourseGroup, ...]:
    """
    Groups sections under their parent CourseGroup and applies the Silent Filter.

    Courses with zero active sections (neither Sustained Mastery, nor Milestone, nor Bottleneck)
    are completely omitted from the resulting tuple.
    """
    sections_by_course: dict[types.CatalogId, list[types.InsightReportSection]] = {}

    for sec in sections:
        parent_id = sec.catalog_id
        if catalog_to_parent_course is not None:
            parent_id = catalog_to_parent_course.get(sec.catalog_id, sec.catalog_id)

        sections_by_course.setdefault(parent_id, []).append(sec)

    course_groups: list[types.InsightCourseGroup] = []

    for course_id, course_sections in sections_by_course.items():
        cat_info = catalog_names.get(course_id)
        course_name = cat_info[0] if cat_info else "درس"
        score = course_scores.get(course_id)

        course_groups.append(
            types.InsightCourseGroup(
                course_id=course_id,
                course_name=course_name,
                score_percentage=score,
                overview_narrative="",
                sections=tuple(course_sections),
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


def resolve_prescription_remedy(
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

        topics_list: list[types.CompletedExamTopicDict] = []
        raw_topics = getattr(s, "topics", ())
        if raw_topics:
            for top in raw_topics:
                top_reasons: types.ReasonsCountDict = {}
                for tk, tv in top.reasons_count.items():
                    top_reason_key = (
                        tk.name if hasattr(tk, "name") else str(tk)
                    ).upper()
                    if top_reason_key in types.ReasonsCountDict.__annotations__:
                        top_reasons[top_reason_key] = tv  # type: ignore[literal-required]
                topics_list.append(
                    {
                        "topic_id": str(top.topic_id),
                        "wrong_count": top.wrong_count,
                        "unanswered_count": top.unanswered_count,
                        "uncertain_correct_count": top.uncertain_correct_count,
                        "reasons_count": top_reasons,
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
                "topics": topics_list,
            }
        )

    return subjects_data


def aggregate_catalog_exam_stats(
    exam_subjects_batch: Iterable[Iterable[types.CompletedExamSubjectDict]],
) -> dict[types.CatalogId, types.AggregatedCatalogExamStats]:
    """Aggregates question volume and reason counts across multiple exams in a period.

    Normalizes subjects and topic-level breakdowns into a unified CatalogId mapping.
    """

    class _CatalogExamStatsAccumulatorDict(TypedDict):
        total: int
        poor_time: int
        forgotten: int

    accum: dict[types.CatalogId, _CatalogExamStatsAccumulatorDict] = {}

    for subjects in exam_subjects_batch:
        for s in subjects:
            try:
                subject_id = types.CatalogId(UUID(str(s["subject_id"])))
            except (ValueError, TypeError):
                subject_id = None

            if subject_id is not None:
                stats = accum.setdefault(
                    subject_id,
                    {"total": 0, "poor_time": 0, "forgotten": 0},
                )
                stats["total"] += int(s.get("total_questions", 0))
                rc = s.get("reasons_count") or {}
                stats["poor_time"] += int(rc.get("POOR_TIME_MANAGEMENT", 0))
                stats["forgotten"] += int(rc.get("FORGOTTEN", 0))

            for top in s.get("topics", []):
                try:
                    topic_id = types.CatalogId(UUID(str(top["topic_id"])))
                except (ValueError, TypeError):
                    topic_id = None

                if topic_id is not None:
                    t_stats = accum.setdefault(
                        topic_id,
                        {"total": 0, "poor_time": 0, "forgotten": 0},
                    )
                    t_total = (
                        int(top.get("wrong_count", 0))
                        + int(top.get("unanswered_count", 0))
                        + int(top.get("uncertain_correct_count", 0))
                    )
                    t_stats["total"] += t_total
                    top_rc = top.get("reasons_count") or {}
                    t_stats["poor_time"] += int(top_rc.get("POOR_TIME_MANAGEMENT", 0))
                    t_stats["forgotten"] += int(top_rc.get("FORGOTTEN", 0))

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


def evaluate_period_clinical_outcomes(
    *,
    ledger: StudentHabitLedger,
    current_exams: Sequence[tuple[dt.date, Iterable[types.CompletedExamSubjectDict]]],
    baseline_exams_subjects: Sequence[Iterable[types.CompletedExamSubjectDict]],
    anchor_review_minutes_by_date: Mapping[dt.date, Mapping[types.CatalogId, int]],
    evaluated_at: dt.datetime,
) -> bool:
    """Evaluates clinical outcomes and pattern resolution across the 14-day cycle.

    Compares the current period's aggregated error rates against the baseline period's rates.
    For each tested catalog item (subject/topic):
    - Updates prescription outcome status (IMPROVED if 0 errors, PARTIALLY_IMPROVED if rate decreased, UNRESOLVED otherwise).
    - Advances pattern consecutive_clean_count if the period has 0 errors for that symptom (2 clean periods = RESOLVED).
    - Increments ANCHOR_PRE_EXAM_REVIEW progress using clamped per-exam averaging across tested dates.
    - Evaluates ANCHOR_PRE_EXAM_REVIEW outcome gated on compliance (preventing unearned clinical cure).
    """
    updated = False

    # Extract exam subjects and map tested dates per catalog item
    exams_subjects_list: list[Iterable[types.CompletedExamSubjectDict]] = []
    tested_dates_by_catalog: dict[types.CatalogId, list[dt.date]] = {}

    for ex_date, subjects in current_exams:
        exams_subjects_list.append(subjects)
        for s in subjects:
            try:
                subject_id = types.CatalogId(UUID(str(s["subject_id"])))
                tested_dates_by_catalog.setdefault(subject_id, []).append(ex_date)
            except (ValueError, TypeError):
                pass

            for top in s.get("topics", []):
                try:
                    topic_id = types.CatalogId(UUID(str(top["topic_id"])))
                    tested_dates_by_catalog.setdefault(topic_id, []).append(ex_date)
                except (ValueError, TypeError):
                    pass

    if not exams_subjects_list:
        return False

    curr_stats = aggregate_catalog_exam_stats(exams_subjects_list)
    if not curr_stats:
        return False

    base_stats = aggregate_catalog_exam_stats(baseline_exams_subjects)

    for cat_id, current in curr_stats.items():
        baseline = base_stats.get(cat_id)
        prev_poor_time_count = (
            baseline["poor_time_count"] if baseline is not None else None
        )
        prev_poor_time_rate = (
            baseline["poor_time_rate"] if baseline is not None else None
        )

        time_outcome = classify_prescription_outcome(
            previous_error_count=prev_poor_time_count,
            current_error_count=current["poor_time_count"],
            previous_error_rate=prev_poor_time_rate,
            current_error_rate=current["poor_time_rate"],
        )

        if ledger.evaluate_prescription_outcome(
            target_catalog_id=cat_id,
            prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
            outcome_status=time_outcome,
            at=evaluated_at,
        ):
            updated = True

        if ledger.evaluate_prescription_outcome(
            target_catalog_id=cat_id,
            prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
            outcome_status=time_outcome,
            at=evaluated_at,
        ):
            updated = True

        # Clean period check for SPEED_DEFICIT (1 clean count per period with 0 errors)
        if current["poor_time_count"] == 0:
            speed_pattern = ledger.patterns.get(
                (types.PatternType.SPEED_DEFICIT, cat_id)
            )
            if (
                speed_pattern is not None
                and speed_pattern.status is not types.PatternStatus.RESOLVED
            ):
                ledger.record_clean_exam(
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

        prev_forgotten_count = (
            baseline["forgotten_count"] if baseline is not None else None
        )
        prev_forgotten_rate = (
            baseline["forgotten_rate"] if baseline is not None else None
        )

        review_outcome = classify_prescription_outcome(
            previous_error_count=prev_forgotten_count,
            current_error_count=current["forgotten_count"],
            previous_error_rate=prev_forgotten_rate,
            current_error_rate=current["forgotten_rate"],
        )

        if ledger.evaluate_prescription_outcome(
            target_catalog_id=cat_id,
            prescription_type=types.PrescriptionType.INCREASE_REVIEW_DOSAGE,
            outcome_status=review_outcome,
            at=evaluated_at,
        ):
            updated = True

        # -------------------------------------------------------------------------
        # ANCHOR_PRE_EXAM_REVIEW: Temporal Compliance & Gated Outcome Evaluation
        # -------------------------------------------------------------------------
        # Find active/pending ANCHOR_PRE_EXAM_REVIEW prescription for this catalog
        anchor_prescription = next(
            (
                p
                for p in ledger.prescriptions
                if p.target_catalog_id == cat_id
                and p.prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
                and p.compliance_status is types.ComplianceStatus.PENDING
            ),
            None,
        )

        if anchor_prescription is not None:
            # 1. Clamped Per-Exam Averaging:
            # When multiple exams are taken in the cycle, each exam has its own distinct pre-exam window.
            # Review done in overlapping windows (or for exams on the same day) naturally prepares the student
            # for both exams, while reviews done on non-overlapping days remain isolated to their respective exam.
            # To avoid cross-exam leakage (e.g. studying 10h before exam 1 covering up 0h before exam 2),
            # each exam's pre-exam minutes is clamped to at most the prescription target, and we evaluate the average.
            rep_pre_exam_mins = 0
            target_mins = anchor_prescription.target_minutes
            dates_tested = tested_dates_by_catalog.get(cat_id, [])

            if dates_tested:
                exam_minutes_list: list[int] = []
                for ed in dates_tested:
                    raw_mins = anchor_review_minutes_by_date.get(ed, {}).get(cat_id, 0)
                    clamped_mins = min(raw_mins, target_mins)
                    exam_minutes_list.append(clamped_mins)

                if exam_minutes_list:
                    rep_pre_exam_mins = round(
                        sum(exam_minutes_list) / len(exam_minutes_list)
                    )

            # 2. Increment Compliance Progress:
            # Increment progress first so compliance status is determined before evaluating clinical outcome.
            if rep_pre_exam_mins > 0 and ledger.increment_prescription_progress(
                target_catalog_id=cat_id,
                prescription_type=types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                minutes=rep_pre_exam_mins,
                at=evaluated_at,
            ):
                updated = True

            # 3. Compliance-Gated Clinical Outcome Evaluation:
            # Pedagogical Invariant: An intervention cannot be credited with a clinical cure if the student
            # never actually complied with the intervention ("unearned cure" fallacy).
            # For ANCHOR_PRE_EXAM_REVIEW, the student was asked to anchor review within 72h of the exam:
            # - If COMPLIED and FORGOTTEN errors reduced/zeroed -> IMPROVED / PARTIALLY_IMPROVED.
            # - If COMPLIED but errors persisted -> UNRESOLVED.
            # - If NOT COMPLIED and errors persisted -> UNRESOLVED.
            # - If NOT COMPLIED but errors dropped coincidentally -> Leave outcome PENDING (not cured by anchor).
            is_complied = (
                anchor_prescription.compliance_status is types.ComplianceStatus.COMPLIED
            )
            if is_complied:
                anchor_outcome: types.OutcomeStatus | None = review_outcome
            else:
                if review_outcome is types.OutcomeStatus.UNRESOLVED:
                    anchor_outcome = types.OutcomeStatus.UNRESOLVED
                else:
                    anchor_outcome = None

            if anchor_outcome is not None and ledger.evaluate_prescription_outcome(
                target_catalog_id=cat_id,
                prescription_type=types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                outcome_status=anchor_outcome,
                at=evaluated_at,
            ):
                updated = True

        # Clean period check for EBBINGHAUS_DECAY (1 clean count per period with 0 errors)
        if current["forgotten_count"] == 0:
            ebbinghaus_pattern = ledger.patterns.get(
                (types.PatternType.EBBINGHAUS_DECAY, cat_id)
            )
            if (
                ebbinghaus_pattern is not None
                and ebbinghaus_pattern.status is not types.PatternStatus.RESOLVED
            ):
                ledger.record_clean_exam(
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
