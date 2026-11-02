from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from . import types


@dataclass(frozen=True, kw_only=True)
class DirectionalDelta:
    accuracy_delta: float
    error_delta: int
    mark_impact: float


@dataclass(frozen=True, kw_only=True)
class EvaluatedSignal:
    category: types.InsightCategory
    pattern_type: types.PatternType
    catalog_id: types.CatalogId
    mark_impact: float
    headline: str
    chart: types.ChartPayload
    prescription_type: types.PrescriptionType | None
    action_text: str
    target_block_count: int = 0
    stability: types.PatternStability = types.PatternStability.ISOLATED
    triggered_exams: tuple[str, ...] = ()
    clean_exams: tuple[str, ...] = ()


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


def evaluate_speed_deficit(
    subject: types.ExamSubjectSnapshot,
    habit: types.HabitTelemetrySnapshot | None,
) -> EvaluatedSignal | None:
    time_management_errors = subject.reasons_count.get("POOR_TIME_MANAGEMENT", 0)
    if time_management_errors <= 0:
        return None

    timed_question_minutes = habit.timed_question_minutes if habit is not None else 0
    total_study_minutes = (
        (
            habit.study_minutes
            + habit.review_minutes
            + habit.video_minutes
            + habit.timed_question_minutes
            + habit.practice_question_minutes
            + habit.educational_question_minutes
            + habit.exam_question_minutes
        )
        if habit is not None
        else 0
    )

    timed_ratio = (
        (timed_question_minutes / total_study_minutes)
        if total_study_minutes > 0
        else 0.0
    )

    # Triggered if timed test ratio is under-dosed (< 25%)
    if timed_ratio < 0.25:
        student_val = round(timed_ratio * 100, 1)
        recommended_val = 35.0
        mark_impact = round(float(time_management_errors * subject.subject_weight), 2)

        return EvaluatedSignal(
            category=types.InsightCategory.BOTTLENECK,
            pattern_type=types.PatternType.SPEED_DEFICIT,
            catalog_id=subject.catalog_id,
            mark_impact=mark_impact,
            headline="کمبود تست‌های زمان‌دار و کنترل زمان",
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=student_val,
                recommended_value=recommended_val,
                unit="PERCENT",
                labels=("درصد تست زمان‌دار شما", "حداقل استاندارد پیشنهادی"),
                data_points=(student_val, recommended_val),
            ),
            prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
            action_text="اضافه کردن ۱ باکس تست زمان‌دار به برنامه مطالعاتی هفتگی",
            target_block_count=1,
        )

    return None


def evaluate_ebbinghaus_decay(
    subject: types.ExamSubjectSnapshot,
    habit: types.HabitTelemetrySnapshot | None,
) -> EvaluatedSignal | None:
    forgotten_errors = subject.reasons_count.get("FORGOTTEN", 0)
    if forgotten_errors <= 0:
        return None

    review_minutes = habit.review_minutes if habit is not None else 0
    recommended_review_minutes = 60.0

    if review_minutes < 45:
        student_val = float(review_minutes)
        mark_impact = round(float(forgotten_errors * subject.subject_weight), 2)

        return EvaluatedSignal(
            category=types.InsightCategory.BOTTLENECK,
            pattern_type=types.PatternType.EBBINGHAUS_DECAY,
            catalog_id=subject.catalog_id,
            mark_impact=mark_impact,
            headline="افت تسلط و فراموشی مطالب به دلیل مرور ناکافی",
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=student_val,
                recommended_value=recommended_review_minutes,
                unit="MINUTES",
                labels=("دقایق مرور شما", "حداقل زمان مرور پیشنهادی"),
                data_points=(student_val, recommended_review_minutes),
            ),
            prescription_type=types.PrescriptionType.INCREASE_REVIEW_DOSAGE,
            action_text="اختصاص یک بازه مرور ۴۸ تا ۷۲ ساعت قبل از آزمون",
            target_block_count=1,
        )

    return None


def evaluate_winning_formula(
    subject: types.ExamSubjectSnapshot,
    habit: types.HabitTelemetrySnapshot | None,
    baseline_accuracy: float | None = None,
) -> EvaluatedSignal | None:
    is_breakthrough = False
    is_zero_error_mastery = False

    if baseline_accuracy is not None and subject.accuracy_rate >= (
        baseline_accuracy + 0.10
    ):
        is_breakthrough = True

    if subject.wrong_count == 0 and subject.total_questions >= 5:
        is_zero_error_mastery = True

    if (
        not is_breakthrough
        and not is_zero_error_mastery
        and subject.accuracy_rate < 0.70
    ):
        return None

    student_val = round(subject.accuracy_rate * 100, 1)
    base_val = (
        round(baseline_accuracy * 100, 1) if baseline_accuracy is not None else 60.0
    )
    mark_impact = round(float(subject.correct_count * subject.subject_weight * 1.5), 2)

    return EvaluatedSignal(
        category=types.InsightCategory.SUPERPOWER,
        pattern_type=types.PatternType.WINNING_FORMULA,
        catalog_id=subject.catalog_id,
        mark_impact=mark_impact,
        headline="نقطه قوت و الگوی مطالعاتی موفق",
        chart=types.ChartPayload(
            chart_type=types.ChartType.TREND_DELTA,
            student_value=student_val,
            recommended_value=base_val,
            unit="PERCENT",
            labels=("درصد پاسخگویی شما", "میانگین مبنای قبلی"),
            data_points=(base_val, student_val),
        ),
        prescription_type=None,
        action_text="تثبیت و استمرار الگوی مطالعاتی فعلی در این درس",
        target_block_count=0,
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
        tuple[
            str, types.ExamAnalysisId, Iterable[types.CompletedExamSubjectDict]
        ]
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


def evaluate_signals(
    *,
    habits: list[types.HabitTelemetrySnapshot],
    snapshots: (
        Mapping[types.CatalogId, types.ExamSubjectSnapshot]
        | Mapping[types.CatalogId, Sequence[types.ExamSubjectSnapshot]]
    ),
) -> list[EvaluatedSignal]:
    detected_signals: list[EvaluatedSignal] = []

    for h in habits:
        if h.catalog_id is None:
            continue

        raw_snaps = snapshots.get(h.catalog_id)
        if raw_snaps is None:
            continue

        subject_snaps: Sequence[types.ExamSubjectSnapshot] = (
            [raw_snaps]
            if isinstance(raw_snaps, types.ExamSubjectSnapshot)
            else list(raw_snaps)
        )
        if not subject_snaps:
            continue

        # 1. Evaluate Speed Deficit with exam timeline
        speed_triggered_exams: list[str] = []
        speed_clean_exams: list[str] = []
        speed_sig: EvaluatedSignal | None = None

        for snap in subject_snaps:
            time_errors = snap.reasons_count.get("POOR_TIME_MANAGEMENT", 0)
            sig = evaluate_speed_deficit(snap, h)
            exam_label = snap.exam_title or "آزمون"
            if sig is not None:
                if speed_sig is None or sig.mark_impact > speed_sig.mark_impact:
                    speed_sig = sig
                if exam_label not in speed_triggered_exams:
                    speed_triggered_exams.append(exam_label)
            elif time_errors == 0:
                if exam_label not in speed_clean_exams:
                    speed_clean_exams.append(exam_label)

        if speed_sig is not None:
            if speed_triggered_exams and speed_clean_exams:
                stability = types.PatternStability.FLUCTUATING
            elif len(speed_triggered_exams) > 1:
                stability = types.PatternStability.PERSISTENT
            else:
                stability = types.PatternStability.ISOLATED

            detected_signals.append(
                EvaluatedSignal(
                    category=speed_sig.category,
                    pattern_type=speed_sig.pattern_type,
                    catalog_id=speed_sig.catalog_id,
                    mark_impact=speed_sig.mark_impact,
                    headline=speed_sig.headline,
                    chart=speed_sig.chart,
                    prescription_type=speed_sig.prescription_type,
                    action_text=speed_sig.action_text,
                    target_block_count=speed_sig.target_block_count,
                    stability=stability,
                    triggered_exams=tuple(speed_triggered_exams),
                    clean_exams=tuple(speed_clean_exams),
                )
            )

        # 2. Evaluate Ebbinghaus Decay with exam timeline
        ebb_triggered_exams: list[str] = []
        ebb_clean_exams: list[str] = []
        ebb_sig: EvaluatedSignal | None = None

        for snap in subject_snaps:
            forgotten = snap.reasons_count.get("FORGOTTEN", 0)
            sig = evaluate_ebbinghaus_decay(snap, h)
            exam_label = snap.exam_title or "آزمون"
            if sig is not None:
                if ebb_sig is None or sig.mark_impact > ebb_sig.mark_impact:
                    ebb_sig = sig
                if exam_label not in ebb_triggered_exams:
                    ebb_triggered_exams.append(exam_label)
            elif forgotten == 0:
                if exam_label not in ebb_clean_exams:
                    ebb_clean_exams.append(exam_label)

        if ebb_sig is not None:
            if ebb_triggered_exams and ebb_clean_exams:
                stability = types.PatternStability.FLUCTUATING
            elif len(ebb_triggered_exams) > 1:
                stability = types.PatternStability.PERSISTENT
            else:
                stability = types.PatternStability.ISOLATED

            detected_signals.append(
                EvaluatedSignal(
                    category=ebb_sig.category,
                    pattern_type=ebb_sig.pattern_type,
                    catalog_id=ebb_sig.catalog_id,
                    mark_impact=ebb_sig.mark_impact,
                    headline=ebb_sig.headline,
                    chart=ebb_sig.chart,
                    prescription_type=ebb_sig.prescription_type,
                    action_text=ebb_sig.action_text,
                    target_block_count=ebb_sig.target_block_count,
                    stability=stability,
                    triggered_exams=tuple(ebb_triggered_exams),
                    clean_exams=tuple(ebb_clean_exams),
                )
            )

        # 3. Evaluate Winning Formula with exam timeline
        win_triggered_exams: list[str] = []
        win_clean_exams: list[str] = []
        win_sig: EvaluatedSignal | None = None

        for snap in subject_snaps:
            sig = evaluate_winning_formula(snap, h)
            exam_label = snap.exam_title or "آزمون"
            if sig is not None:
                if win_sig is None or sig.mark_impact > win_sig.mark_impact:
                    win_sig = sig
                if exam_label not in win_triggered_exams:
                    win_triggered_exams.append(exam_label)
            else:
                if exam_label not in win_clean_exams:
                    win_clean_exams.append(exam_label)

        if win_sig is not None:
            if win_triggered_exams and win_clean_exams:
                stability = types.PatternStability.FLUCTUATING
            elif len(win_triggered_exams) > 1:
                stability = types.PatternStability.PERSISTENT
            else:
                stability = types.PatternStability.ISOLATED

            detected_signals.append(
                EvaluatedSignal(
                    category=win_sig.category,
                    pattern_type=win_sig.pattern_type,
                    catalog_id=win_sig.catalog_id,
                    mark_impact=win_sig.mark_impact,
                    headline=win_sig.headline,
                    chart=win_sig.chart,
                    prescription_type=win_sig.prescription_type,
                    action_text=win_sig.action_text,
                    target_block_count=win_sig.target_block_count,
                    stability=stability,
                    triggered_exams=tuple(win_triggered_exams),
                    clean_exams=tuple(win_clean_exams),
                )
            )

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
                chart.recommended_value
                if chart.recommended_value is not None
                else 0.0
            ),
            mark_impact=sig.mark_impact,
            stability=sig.stability,
            triggered_exams=sig.triggered_exams,
            clean_exams=sig.clean_exams,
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
            target_block_count=sig.target_block_count,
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
