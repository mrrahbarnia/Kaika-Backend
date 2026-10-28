from dataclasses import dataclass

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

    accuracy_delta = round(
        current_exam.accuracy_rate - previous_exam.accuracy_rate, 4
    )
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

    timed_minutes = habit.timed_question_minutes if habit is not None else 0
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
        (timed_minutes / total_study_minutes) if total_study_minutes > 0 else 0.0
    )

    # Triggered if timed test ratio is under-dosed (< 25%)
    if timed_ratio < 0.25:
        student_val = round(timed_ratio * 100, 1)
        recommended_val = 35.0
        mark_impact = round(
            float(time_management_errors * subject.subject_weight), 2
        )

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

    if not is_breakthrough and not is_zero_error_mastery and subject.accuracy_rate < 0.70:
        return None

    student_val = round(subject.accuracy_rate * 100, 1)
    base_val = (
        round(baseline_accuracy * 100, 1) if baseline_accuracy is not None else 60.0
    )
    mark_impact = round(
        float(subject.correct_count * subject.subject_weight * 1.5), 2
    )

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
    superpowers = [
        s for s in signals if s.category is types.InsightCategory.SUPERPOWER
    ]
    bottlenecks = [
        s for s in signals if s.category is types.InsightCategory.BOTTLENECK
    ]

    superpowers.sort(key=lambda s: s.mark_impact, reverse=True)
    bottlenecks.sort(key=lambda s: s.mark_impact, reverse=True)

    curated = superpowers[:max_superpowers] + bottlenecks[:max_bottlenecks]
    return curated
