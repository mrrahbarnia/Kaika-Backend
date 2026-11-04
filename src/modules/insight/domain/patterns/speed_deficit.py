from typing import TypedDict, cast

from .. import types
from ..types import AcademicTrack
from .base import EvaluationContext, EvaluationOutcome

# Default fallback seconds per question when academic context/subject is unspecified
DEFAULT_STANDARD_PACE_SECONDS: int = 80

# Subject keyword fallback map (case-insensitive Persian substring match)
SUBJECT_KEYWORD_FALLBACK_PACE: dict[str, int] = {
    "زیست": 60,
    "شیمی": 60,
    "فیزیک": 80,
    "ریاضی": 90,
    "حسابان": 95,
    "هندسه": 95,
    "گسسته": 95,
    "زمین": 60,
    "ادبیات": 60,
    "فنون": 60,
    "عربی": 60,
    "فلسفه": 60,
    "منطق": 60,
    "تاریخ": 50,
    "جغرافیا": 50,
    "جامعه": 50,
    "اقتصاد": 50,
    "روان": 60,
}

# (grade_ordinal, track_code, subject_keyword) -> standard_seconds_per_question
SEMANTIC_CURRICULUM_PACE_MAP: dict[tuple[int, AcademicTrack | None, str], int] = {
    # Grade 12 Experimental (تجربی دوازدهم)
    (12, "experimental_sciences", "زیست"): 60,
    (12, "experimental_sciences", "شیمی"): 60,
    (12, "experimental_sciences", "ریاضی"): 90,
    (12, "experimental_sciences", "فیزیک"): 80,
    (12, "experimental_sciences", "زمین"): 60,
    # Grade 12 Mathematics (ریاضی دوازدهم)
    (12, "mathematics", "حسابان"): 95,
    (12, "mathematics", "ریاضی"): 95,
    (12, "mathematics", "هندسه"): 95,
    (12, "mathematics", "گسسته"): 95,
    (12, "mathematics", "فیزیک"): 77,
    (12, "mathematics", "شیمی"): 60,
    # Grade 12 Humanities (انسانی دوازدهم)
    (12, "humanities", "ریاضی"): 90,
    (12, "humanities", "ادبیات"): 60,
    (12, "humanities", "فنون"): 60,
    (12, "humanities", "عربی"): 60,
    (12, "humanities", "فلسفه"): 60,
    (12, "humanities", "منطق"): 60,
    # Grade 11 Experimental (تجربی یازدهم)
    (11, "experimental_sciences", "زیست"): 75,
    (11, "experimental_sciences", "شیمی"): 75,
    (11, "experimental_sciences", "ریاضی"): 110,
    (11, "experimental_sciences", "فیزیک"): 100,
    # Grade 11 Mathematics (ریاضی یازدهم)
    (11, "mathematics", "حسابان"): 110,
    (11, "mathematics", "ریاضی"): 110,
    (11, "mathematics", "هندسه"): 110,
    (11, "mathematics", "فیزیک"): 95,
    (11, "mathematics", "شیمی"): 75,
    # Grade 10 Experimental & Math (دهم)
    (10, "experimental_sciences", "زیست"): 80,
    (10, "experimental_sciences", "شیمی"): 80,
    (10, "experimental_sciences", "ریاضی"): 120,
    (10, "experimental_sciences", "فیزیک"): 105,
    (10, "mathematics", "ریاضی"): 120,
    (10, "mathematics", "فیزیک"): 105,
    (10, "mathematics", "شیمی"): 80,
}


def get_standard_pace_seconds(
    *,
    grade_ordinal: int | None = None,
    track_code: AcademicTrack | None = None,
    subject_name: str | None = None,
) -> int:
    """Resolves standard seconds-per-question pace based on semantic academic context and subject."""
    if subject_name is None:
        return DEFAULT_STANDARD_PACE_SECONDS

    normalized_subj = subject_name.strip()

    if grade_ordinal is not None:
        for (g, t, kw), pace in SEMANTIC_CURRICULUM_PACE_MAP.items():
            if (
                g == grade_ordinal
                and (t is None or t == track_code)
                and kw in normalized_subj
            ):
                return pace

    for kw, pace in SUBJECT_KEYWORD_FALLBACK_PACE.items():
        if kw in normalized_subj:
            return pace

    return DEFAULT_STANDARD_PACE_SECONDS


class SpeedDeficitDiagnostics(TypedDict):
    unreported_blocks_count: int
    pace_ratio: float | None


def evaluate_speed_deficit(
    subject: types.ExamSubjectSnapshot,
    habit: types.HabitTelemetrySnapshot | None = None,
    *,
    habit_summary: types.QuestionBlockTelemetrySummary | None = None,
    grade_ordinal: int | None = None,
    track_code: AcademicTrack | None = None,
    subject_name: str | None = None,
) -> types.EvaluatedSignal | None:
    time_management_errors = subject.reasons_count.get("POOR_TIME_MANAGEMENT", 0)
    if time_management_errors <= 0:
        return None

    mark_impact = round(float(time_management_errors * subject.subject_weight), 2)

    unreported_blocks = 0
    if habit_summary is not None:
        unreported_blocks = max(
            0, habit_summary.total_executed_blocks - habit_summary.reported_blocks_count
        )

    standard_pace = get_standard_pace_seconds(
        grade_ordinal=grade_ordinal,
        track_code=track_code,
        subject_name=subject_name,
    )

    # 1. Telemetry-only fallback check (when granular block reports are absent)
    if habit_summary is None and habit is not None:
        total_study_minutes = (
            habit.study_minutes
            + habit.review_minutes
            + habit.video_minutes
            + habit.timed_question_minutes
            + habit.practice_question_minutes
            + habit.educational_question_minutes
            + habit.exam_question_minutes
        )
        if total_study_minutes > 0:
            timed_ratio = habit.timed_question_minutes / total_study_minutes
            if timed_ratio >= 0.25:
                return None

    # 2. Foundational Mastery Gate: < 50% accuracy in EDUCATIONAL blocks
    if habit_summary is not None and habit_summary.educational_attempted >= 10:
        edu_acc = (
            habit_summary.educational_correct / habit_summary.educational_attempted
        )
        if edu_acc < 0.50:
            student_acc = round(edu_acc * 100, 1)
            recommended_acc = 70.0
            diag: SpeedDeficitDiagnostics = {
                "unreported_blocks_count": unreported_blocks,
                "pace_ratio": None,
            }
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline="نیاز به تقویت یادگیری مفهومی و تست آموزشی قبل از آزمون زمان‌دار",
                chart=types.ChartPayload(
                    chart_type=types.ChartType.RATIO_COMPARISON,
                    student_value=student_acc,
                    recommended_value=recommended_acc,
                    unit="PERCENT",
                    labels=(
                        "درصد پاسخ درست شما در تست آموزشی",
                        "حداقل درصد تسلط پیشنهادی",
                    ),
                    data_points=(student_acc, recommended_acc),
                ),
                prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                action_text="تمرکز بر حل تست‌های آموزشی بدون زمان جهت تثبیت مفاهیم و الگوهای حل",
                target_block_count=2,
                diagnostic_facts=cast(types.DiagnosticFacts, diag),
            )

    # 3. Granular Speed / Pace Evaluation in relevant modes (TIMED, PRACTICE, EXAM)
    relevant_attempted = (
        habit_summary.relevant_attempted if habit_summary is not None else 0
    )
    relevant_seconds = (
        habit_summary.relevant_seconds if habit_summary is not None else 0
    )

    if relevant_attempted >= 15 and relevant_seconds > 0:
        actual_pace = round(relevant_seconds / relevant_attempted, 1)
        pace_ratio = round(actual_pace / standard_pace, 2)

        if pace_ratio <= 1.0:
            return None

        diag_measured: SpeedDeficitDiagnostics = {
            "unreported_blocks_count": unreported_blocks,
            "pace_ratio": pace_ratio,
        }

        if pace_ratio <= 1.30:
            # Tier 1: Minor Pace Deficit (1.0x to 1.3x)
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline="تنظیم ریتم و سرعت تست‌زنی با زمان نقصانی",
                chart=types.ChartPayload(
                    chart_type=types.ChartType.RATIO_COMPARISON,
                    student_value=actual_pace,
                    recommended_value=float(standard_pace),
                    unit="SECONDS_PER_QUESTION",
                    labels=(
                        "میانگین زمان هر تست شما (ثانیه)",
                        f"زمان استاندارد آزمون ({standard_pace} ثانیه)",
                    ),
                    data_points=(actual_pace, float(standard_pace)),
                ),
                prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
                action_text=f"اجرای تست‌های زمان‌دار با ریتم استاندارد ({standard_pace} ثانیه) و تمرین زمان نقصانی",
                target_block_count=1,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_measured),
            )
        elif pace_ratio <= 1.70:
            # Tier 2: Moderate Pace Deficit (1.3x to 1.7x)
            stepped_target = round(standard_pace * 1.25, 0)
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline="بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان",
                chart=types.ChartPayload(
                    chart_type=types.ChartType.RATIO_COMPARISON,
                    student_value=actual_pace,
                    recommended_value=float(standard_pace),
                    unit="SECONDS_PER_QUESTION",
                    labels=(
                        "میانگین زمان هر تست شما (ثانیه)",
                        f"زمان استاندارد آزمون ({standard_pace} ثانیه)",
                    ),
                    data_points=(actual_pace, float(standard_pace)),
                ),
                prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
                action_text=f"کاهش پله‌ای زمان حل تست به سمت {int(stepped_target)} ثانیه و تمرین استراتژی ضربدر و منها",
                target_block_count=2,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_measured),
            )
        else:
            # Tier 3: Severe Pace Deficit (> 1.7x)
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline="چالش جدی در سرعت حل و نیاز به تسلط بر الگوهای تست",
                chart=types.ChartPayload(
                    chart_type=types.ChartType.RATIO_COMPARISON,
                    student_value=actual_pace,
                    recommended_value=float(standard_pace),
                    unit="SECONDS_PER_QUESTION",
                    labels=(
                        "میانگین زمان هر تست شما (ثانیه)",
                        f"زمان استاندارد آزمون ({standard_pace} ثانیه)",
                    ),
                    data_points=(actual_pace, float(standard_pace)),
                ),
                prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                action_text="حل مجموعه‌های تستی با زمان آزاد برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات",
                target_block_count=2,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_measured),
            )

    # 3. Default Fallback (Insufficient reports or zero blocks)
    diag_fallback: SpeedDeficitDiagnostics = {
        "unreported_blocks_count": unreported_blocks,
        "pace_ratio": None,
    }
    return types.EvaluatedSignal(
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.SPEED_DEFICIT,
        catalog_id=subject.catalog_id,
        mark_impact=mark_impact,
        headline="کمبود تست‌های زمان‌دار و کنترل زمان",
        chart=types.ChartPayload(
            chart_type=types.ChartType.RATIO_COMPARISON,
            student_value=0.0,
            recommended_value=float(standard_pace),
            unit="SECONDS_PER_QUESTION",
            labels=("زمان ثبت‌شده در برنامه", f"زمان استاندارد ({standard_pace} ثانیه)"),
            data_points=(0.0, float(standard_pace)),
        ),
        prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
        action_text="اضافه کردن ۱ باکس تست زمان‌دار به برنامه مطالعاتی هفتگی",
        target_block_count=1,
        diagnostic_facts=cast(types.DiagnosticFacts, diag_fallback),
    )


class SpeedDeficitEvaluator:
    @property
    def pattern_type(self) -> types.PatternType:
        return types.PatternType.SPEED_DEFICIT

    def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome:
        time_errors = ctx.snapshot.reasons_count.get("POOR_TIME_MANAGEMENT", 0)
        sig = evaluate_speed_deficit(
            ctx.snapshot,
            ctx.habit,
            habit_summary=ctx.habit_summary,
            grade_ordinal=ctx.grade_ordinal,
            track_code=ctx.track_code,
            subject_name=ctx.subject_name,
        )
        return EvaluationOutcome(signal=sig, is_clean=time_errors == 0)
