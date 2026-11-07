import datetime as dt
from collections.abc import Sequence
from typing import TypedDict, cast

from .. import types
from .base import EvaluationContext, EvaluationOutcome
from .speed_deficit import format_prescription_target_text

COMPUTATIONAL_KEYWORDS: tuple[str, ...] = (
    "ریاضی",
    "حسابان",
    "هندسه",
    "گسسته",
    "فیزیک",
    "math",
    "physics",
    "geometry",
    "calculus",
)


def is_computational_subject(subject_name: str | None) -> bool:
    """Classifies whether the subject is computational/problem-solving based on keyword matching."""
    if not subject_name:
        return False

    normalized = subject_name.strip().lower()
    return any(kw in normalized for kw in COMPUTATIONAL_KEYWORDS)


def calculate_prescribed_review_target(weekly_study_minutes: int) -> int:
    """
    Calculates weekly review target dosage (18% of weekly study volume).

    Bounded between 30 and 90 minutes, rounded to 15-minute increments.
    Defaults to 45 minutes if weekly study volume is zero.
    """
    if weekly_study_minutes <= 0:
        return 45

    raw_dosage = weekly_study_minutes * 0.18
    rounded_dosage = int(round(raw_dosage / 15.0) * 15)

    return max(30, min(90, rounded_dosage))


class EbbinghausDecayDiagnostics(TypedDict):
    prior_7d_review_minutes: int
    pre_exam_review_minutes: int
    pre_exam_review_ratio: float | None
    standard_review_dosage: int
    forgotten_errors: int
    prescribed_target_minutes: int
    discipline: str
    weekly_variance_detected: bool
    variance_note: str | None


def evaluate_ebbinghaus_decay(
    subject: types.ExamSubjectSnapshot,
    habit: types.HabitTelemetrySnapshot | None = None,
    *,
    subject_name: str | None = None,
    pending_prescriptions: Sequence[types.PrescriptionType] = (),
    weekly_study_minutes: int = 0,
    weekly_variance_detected: bool = False,
    variance_note: str | None = None,
) -> types.EvaluatedSignal | None:
    forgotten_errors = subject.reasons_count.get("FORGOTTEN", 0)
    if forgotten_errors < 2:
        return None

    # Dominant mistake gate: FORGOTTEN must rank among the top 2 mistake causes in that subject
    reasons_higher_than_forgotten = 0
    for reason, count in subject.reasons_count.items():
        if (
            reason != "FORGOTTEN"
            and isinstance(count, int)
            and count > forgotten_errors
        ):
            reasons_higher_than_forgotten += 1
    if reasons_higher_than_forgotten >= 2:
        return None

    # Calculate review minutes: if daily_review_minutes is available,
    # evaluate the exact 7-day prior window [exam_date - 7 days, exam_date]
    # and the 72-hour window [exam_date - 3 days, exam_date] for this specific exam;
    # otherwise fallback to scalar snapshots.
    if (habit is not None) and (habit.daily_review_minutes):
        prior_7d_start = subject.exam_date - dt.timedelta(days=7)
        pre_exam_start = subject.exam_date - dt.timedelta(days=3)
        prior_7d_review_minutes = sum(
            mins
            for d, mins in habit.daily_review_minutes.items()
            if prior_7d_start <= d <= subject.exam_date
        )
        pre_exam_review_minutes = sum(
            mins
            for d, mins in habit.daily_review_minutes.items()
            if pre_exam_start <= d <= subject.exam_date
        )
    else:
        prior_7d_review_minutes = habit.review_minutes if habit is not None else 0
        pre_exam_review_minutes = (
            habit.pre_exam_review_minutes if habit is not None else 0
        )

    weekly_dosage = calculate_prescribed_review_target(weekly_study_minutes)
    standard_dosage = weekly_dosage
    prescribed_target_minutes = weekly_dosage * 2

    pre_exam_ratio: float | None = (
        round(pre_exam_review_minutes / prior_7d_review_minutes, 4)
        if prior_7d_review_minutes > 0
        else None
    )

    is_computational = is_computational_subject(subject_name)
    discipline_str = "computational" if is_computational else "memorizing"

    target_text = format_prescription_target_text(prescribed_target_minutes)

    # Clinical Scenario A: Severe review deficit in the week leading to exam
    if prior_7d_review_minutes < standard_dosage:
        student_val = float(prior_7d_review_minutes)
        recommended_val = float(standard_dosage)
        headline = "افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون"
        if is_computational:
            action_text = f"افزایش واحدهای مطالعاتی مرور و حل مجدد تست‌های علامت‌دار ({target_text})"
        else:
            action_text = f"افزایش واحدهای مطالعاتی مرور در برنامه هفتگی و تثبیت نکات کلیدی ({target_text})"

        chart = types.ChartPayload(
            chart_type=types.ChartType.RATIO_COMPARISON,
            student_value=student_val,
            recommended_value=recommended_val,
            unit="MINUTES",
            labels=(
                "دقایق مرور شما در هفته قبل از آزمون",
                "حداقل زمان مرور هفتگی پیشنهادی",
            ),
            data_points=(student_val, recommended_val),
        )
        prescription_type = types.PrescriptionType.INCREASE_REVIEW_DOSAGE

    # Clinical Scenario B: Premature review / temporal decay (pre_exam_ratio < 0.25)
    elif (pre_exam_ratio is None) or (pre_exam_ratio < 0.25):
        student_pct = round((pre_exam_ratio or 0.0) * 100.0, 1)
        recommended_pct = 25.0
        headline = "فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها"
        if is_computational:
            action_text = f"انتقال واحدهای مطالعاتی مرور به ۴۸ تا ۷۲ ساعت قبل از آزمون و بازخوانی فرمول‌ها ({target_text})"
        else:
            action_text = f"انتقال واحدهای مطالعاتی مرور به بازه ۴۸ تا ۷۲ ساعت پیش از آزمون با روش بازیابی سریع ({target_text})"

        chart = types.ChartPayload(
            chart_type=types.ChartType.RATIO_COMPARISON,
            student_value=student_pct,
            recommended_value=recommended_pct,
            unit="PERCENT",
            labels=(
                "سهم مرور در ۷۲ ساعت قبل از آزمون",
                "حداقل سهم مرور متصل به آزمون",
            ),
            data_points=(student_pct, recommended_pct),
        )
        prescription_type = types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW

    # Clinical Scenario C: Passive review illusion (high review & timely, but forgotten errors dominant)
    else:
        student_val = float(prior_7d_review_minutes)
        recommended_val = float(standard_dosage)
        headline = "نیاز به تغییر روش مرور از روخوانی به بازیابی فعال"
        if is_computational:
            action_text = f"تغییر شیوه مرور از روخوانی پاسخ‌ها به حل مستقل تیپ‌تست‌های کلیدی بدون نگاه به پاسخ‌نامه ({target_text})"
        else:
            action_text = f"جایگزینی روخوانی با بازیابی فعال (پوشاندن متن و یادآوری فعال نکات، یا توضیح به خود) ({target_text})"

        chart = types.ChartPayload(
            chart_type=types.ChartType.RATIO_COMPARISON,
            student_value=student_val,
            recommended_value=recommended_val,
            unit="MINUTES",
            labels=("دقایق مرور ثبت‌شده شما", "حداقل زمان مرور مورد نیاز"),
            data_points=(student_val, recommended_val),
        )
        prescription_type = types.PrescriptionType.INCREASE_REVIEW_DOSAGE

    # Pure, honest count of questions lost on the exam
    mark_impact = float(forgotten_errors)
    diag: EbbinghausDecayDiagnostics = {
        "prior_7d_review_minutes": prior_7d_review_minutes,
        "pre_exam_review_minutes": pre_exam_review_minutes,
        "pre_exam_review_ratio": pre_exam_ratio,
        "standard_review_dosage": standard_dosage,
        "forgotten_errors": forgotten_errors,
        "prescribed_target_minutes": prescribed_target_minutes,
        "discipline": discipline_str,
        "weekly_variance_detected": weekly_variance_detected,
        "variance_note": variance_note,
    }

    return types.EvaluatedSignal(
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.EBBINGHAUS_DECAY,
        catalog_id=subject.catalog_id,
        mark_impact=mark_impact,
        headline=headline,
        chart=chart,
        prescription_type=prescription_type,
        action_text=action_text,
        target_minutes=prescribed_target_minutes,
        diagnostic_facts=cast(types.DiagnosticFacts, diag),
    )


class EbbinghausDecayEvaluator:
    @property
    def pattern_type(self) -> types.PatternType:
        return types.PatternType.EBBINGHAUS_DECAY

    def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome:
        forgotten = ctx.snapshot.reasons_count.get("FORGOTTEN", 0)
        sig = evaluate_ebbinghaus_decay(
            subject=ctx.snapshot,
            habit=ctx.habit,
            subject_name=ctx.subject_name,
            pending_prescriptions=ctx.pending_prescriptions,
            weekly_study_minutes=ctx.subject_weekly_minutes,
            weekly_variance_detected=ctx.weekly_variance_detected,
            variance_note=ctx.variance_note,
        )
        return EvaluationOutcome(signal=sig, is_clean=forgotten == 0)


__all__ = [
    "EbbinghausDecayDiagnostics",
    "EbbinghausDecayEvaluator",
    "calculate_prescribed_review_target",
    "evaluate_ebbinghaus_decay",
    "is_computational_subject",
]
