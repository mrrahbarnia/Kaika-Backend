import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Any, TypedDict
from uuid import UUID

from . import types
from .patterns import (
    ALL_PATTERNS,
    EvaluationContext,
    PatternEvaluator,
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


def curate_primary_bottlenecks_per_catalog(
    signals: Sequence[EvaluatedSignal],
    *,
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]],
    active_patterns_by_catalog: Mapping[types.CatalogId, types.PatternType],
) -> list[EvaluatedSignal]:
    """Curates at most one primary bottleneck per catalog/subject.

    For each catalog:
    1. Active stickiness: If the student already has an active unresolved pattern for this catalog
       and that same pattern re-triggered in this exam, stick to it.
    2. Error frequency dominance: Compare candidate bottleneck signals by question error count;
       the signal with strictly highest error frequency wins.
    3. Discipline tie-breaker: If frequencies are tied, resolve based on subject nature
       (computational prioritizes SPEED_DEFICIT; descriptive prioritizes EBBINGHAUS_DECAY).
       If still tied, deterministically pick the first encountered.

    The curated primary bottlenecks across all subjects are returned sorted descending
    by error frequency.
    """
    bottlenecks = [s for s in signals if s.category is types.InsightCategory.BOTTLENECK]
    if not bottlenecks:
        return []

    # Group candidate bottlenecks by catalog_id
    by_catalog: dict[types.CatalogId, list[EvaluatedSignal]] = {}
    for sig in bottlenecks:
        by_catalog.setdefault(sig.catalog_id, []).append(sig)

    curated: list[EvaluatedSignal] = []

    for cat_id, candidates in by_catalog.items():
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

        # Step 2: Compare by error frequency & Step 3: Discipline tie-breaker
        cat_info = catalog_names.get(cat_id)
        subject_name = cat_info[0] if cat_info else None

        def candidate_sort_key(
            s: EvaluatedSignal, _subj: str | None = subject_name
        ) -> tuple[int, float]:
            freq = get_signal_error_frequency(s)
            weight = get_bottleneck_discipline_weight(s.pattern_type, _subj)

            return (freq, weight)

        best_candidate = max(candidates, key=candidate_sort_key)
        curated.append(best_candidate)

    # Sort all curated bottlenecks across catalogs descending by error frequency
    curated.sort(key=get_signal_error_frequency, reverse=True)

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

    Iterates over each exam in the timeline to:
    1. Determine whether the pattern triggered or if the student demonstrated clean performance.
    2. Select the candidate signal with the highest mark impact as the representative evidence.
    3. Categorize multi-exam stability:
       - FLUCTUATING: Pattern triggered in some exams, but student was clean in others.
       - PERSISTENT: Pattern triggered across multiple consecutive exams without clean occurrences.
       - ISOLATED: Pattern observed in only a single exam.
    """
    triggered_exams: list[str] = []
    clean_exams: list[str] = []
    best_sig: EvaluatedSignal | None = None

    for snap in subject_snaps:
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
            # Retain the signal with the highest mark impact as the representative evidence card
            if best_sig is None or outcome.signal.mark_impact > best_sig.mark_impact:
                best_sig = outcome.signal
            if exam_label not in triggered_exams:
                triggered_exams.append(exam_label)

        elif outcome.is_clean:
            # Record exams where the student explicitly satisfied clean criteria (e.g. adequate review/speed)
            if exam_label not in clean_exams:
                clean_exams.append(exam_label)

    # If the pattern never triggered in any exam along the timeline, no signal is emitted
    if best_sig is None:
        return None

    # Classify pattern stability across the multi-exam timeline
    if triggered_exams and clean_exams:
        stability = types.PatternStability.FLUCTUATING
    elif len(triggered_exams) > 1:
        stability = types.PatternStability.PERSISTENT
    else:
        stability = types.PatternStability.ISOLATED

    # Return the representative signal enriched with timeline stability and exam lists
    return replace(
        best_sig,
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
    habit_summaries: (
        Mapping[types.CatalogId, types.QuestionBlockTelemetrySummary] | None
    ) = None,
    grade_ordinal: int | None = None,
    track_code: AcademicTrack | None = None,
    catalog_names: (Mapping[types.CatalogId, tuple[str, str | None]] | None) = None,
    pending_prescriptions_by_catalog: (
        Mapping[types.CatalogId, Sequence[types.PrescriptionType]] | None
    ) = None,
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
        h_summary = habit_summaries.get(cat_id) if habit_summaries else None
        cat_info = catalog_names.get(cat_id) if catalog_names is not None else None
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

        cat_pending_prescriptions = (
            pending_prescriptions_by_catalog.get(cat_id, ())
            if pending_prescriptions_by_catalog is not None
            else ()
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
        occurrences = pattern_occurrences.get(pattern_key, 0)
        if occurrences >= 1:
            confidence_level = types.ConfidenceLevel.CONFIRMED
            repetition_count = occurrences + 1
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

    superpowers_count = sum(
        1 for s in final_sections if s.category is types.InsightCategory.SUPERPOWER
    )
    bottlenecks_count = sum(
        1 for s in final_sections if s.category is types.InsightCategory.BOTTLENECK
    )

    return types.StructuredReportPayload(
        general_narrative=general_narrative,
        summary=types.ReportSummaryPayload(
            total_superpowers=superpowers_count,
            total_bottlenecks=bottlenecks_count,
            has_habit_telemetry=has_habit_telemetry,
        ),
        sections=tuple(final_sections),
    )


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
