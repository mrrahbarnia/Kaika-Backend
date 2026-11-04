from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID

from . import types
from .patterns import (
    ALL_PATTERNS,
    EvaluationContext,
    PatternEvaluator,
)
from .types import AcademicTrack, EvaluatedSignal


@dataclass(frozen=True, kw_only=True)
class DirectionalDelta:
    accuracy_delta: float
    error_delta: int
    mark_impact: float


def evaluate_directional_deltas(
    current_exam: types.ExamSubjectSnapshot,
    previous_exam: types.ExamSubjectSnapshot | None,
) -> DirectionalDelta:
    if previous_exam is None:
        return DirectionalDelta(
            accuracy_delta=0.0,
            error_delta=0,
            mark_impact=float(current_exam.wrong_count * current_exam.subject_weight),
        )

    accuracy_delta = round(current_exam.accuracy_rate - previous_exam.accuracy_rate, 4)
    error_delta = current_exam.wrong_count - previous_exam.wrong_count
    mark_impact = round(abs(error_delta) * current_exam.subject_weight, 2)

    return DirectionalDelta(
        accuracy_delta=accuracy_delta,
        error_delta=error_delta,
        mark_impact=mark_impact,
    )


def curate_top_signals(
    signals: list[EvaluatedSignal],
    max_superpowers: int = 2,
    max_bottlenecks: int = 2,
) -> list[EvaluatedSignal]:
    superpowers = [s for s in signals if s.category is types.InsightCategory.SUPERPOWER]
    bottlenecks = [s for s in signals if s.category is types.InsightCategory.BOTTLENECK]

    superpowers.sort(key=lambda s: s.mark_impact, reverse=True)
    bottlenecks.sort(key=lambda s: s.mark_impact, reverse=True)

    curated = superpowers[:max_superpowers] + bottlenecks[:max_bottlenecks]
    return curated


def hydrate_catalog_snapshots(
    exam_records: Iterable[
        tuple[str, types.ExamAnalysisId, Iterable[types.CompletedExamSubjectDict]]
    ],
) -> dict[types.CatalogId, list[types.ExamSubjectSnapshot]]:
    """Hydrates all exam subject snapshots grouped by catalog item preserving exam attribution."""
    snapshots: dict[types.CatalogId, list[types.ExamSubjectSnapshot]] = {}

    for exam_title, exam_id, subjects in exam_records:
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
            )
            snapshots.setdefault(catalog_id, []).append(snap)

    return snapshots


def hydrate_subject_snapshots(
    subjects: Iterable[types.CompletedExamSubjectDict],
    *,
    exam_analysis_id: types.ExamAnalysisId,
    exam_title: str,
) -> dict[types.CatalogId, types.ExamSubjectSnapshot]:
    snapshots: dict[types.CatalogId, types.ExamSubjectSnapshot] = {}

    for s_dict in subjects:
        try:
            catalog_id = types.CatalogId(UUID(str(s_dict["subject_id"])))
        except (ValueError, TypeError):
            continue

        if catalog_id in snapshots:
            continue

        accuracy_rate = round(float(s_dict["score_percentage"]) / 100.0, 4)

        snapshots[catalog_id] = types.ExamSubjectSnapshot(
            catalog_id=catalog_id,
            total_questions=int(s_dict["total_questions"]),
            correct_count=int(s_dict["correct_count"]),
            wrong_count=int(s_dict["wrong_count"]),
            unanswered_count=int(s_dict["unanswered_count"]),
            accuracy_rate=accuracy_rate,
            reasons_count=s_dict["reasons_count"],
            exam_analysis_id=exam_analysis_id,
            exam_title=exam_title,
        )

    return snapshots


def evaluate_pattern_timeline(
    evaluator: PatternEvaluator,
    subject_snaps: Sequence[types.ExamSubjectSnapshot],
    *,
    habit: types.HabitTelemetrySnapshot | None,
    habit_summary: types.QuestionBlockTelemetrySummary | None,
    grade_ordinal: int | None,
    track_code: AcademicTrack | None,
    subject_name: str | None,
    has_pending_foundational_prescription: bool = False,
    subject_weekly_minutes: int = 0,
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
            has_pending_foundational_prescription=has_pending_foundational_prescription,
            subject_weekly_minutes=subject_weekly_minutes,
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
    """Evaluates learning behavior patterns across curriculum catalogs by correlating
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
            )
            if h is not None
            else 0
        )
        subject_weekly_minutes = max(0, total_study_mins // 2)

        has_foundational = False
        if pending_prescriptions_by_catalog is not None:
            prescs = pending_prescriptions_by_catalog.get(cat_id, ())
            has_foundational = (
                types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE in prescs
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
                has_pending_foundational_prescription=has_foundational,
                subject_weekly_minutes=subject_weekly_minutes,
            )
            if sig is not None:
                detected_signals.append(sig)

    return detected_signals


def build_report_sections(
    signals: Sequence[EvaluatedSignal],
    *,
    pattern_occurrences: Mapping[tuple[types.PatternType, types.CatalogId], int],
    catalog_names: Mapping[types.CatalogId, tuple[str, str | None]] | None = None,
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

        cat_info = catalog_names.get(sig.catalog_id) if catalog_names else None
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

    return types.BlockTelemetryBreakdown(
        study_minutes=study_minutes,
        review_minutes=review_minutes,
        video_minutes=video_minutes,
        timed_question_minutes=timed_question_minutes,
        practice_question_minutes=practice_question_minutes,
        educational_question_minutes=educational_question_minutes,
        exam_question_minutes=exam_question_minutes,
        question_blocks_executed_count=question_blocks_executed_count,
    )


def resolve_prescription_remedy(
    *,
    block_kind: types.TelemetryBlockKind,
    question_mode: types.TelemetryQuestionMode | None,
) -> types.PrescriptionType | None:
    if (
        block_kind is types.TelemetryBlockKind.QUESTIONS
        and question_mode is types.TelemetryQuestionMode.TIMED
    ):
        return types.PrescriptionType.ADD_TIMED_TESTS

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

        subjects_data.append(
            {
                "subject_id": str(s.subject_id),
                "score_percentage": s.score_percentage,
                "total_questions": s.total_questions,
                "correct_count": s.correct_count,
                "wrong_count": s.wrong_count,
                "unanswered_count": s.unanswered_count,
                "reasons_count": reasons_dict,
            }
        )

    return subjects_data
