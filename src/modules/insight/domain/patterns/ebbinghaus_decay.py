import datetime as dt
from typing import NotRequired, TypedDict, cast

from .. import types
from .base import (
    EvaluationContext,
    EvaluationOutcome,
    format_pre_exam_anchor_target_text,
    format_prescription_target_text,
    is_computational_subject,
)

# Pre-exam review anchor horizon: 48 hours immediately preceding the exam ([exam_date - 2 days, exam_date])
PRE_EXAM_REVIEW_WINDOW_DAYS: int = 2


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
    standard_review_dosage: int
    forgotten_errors: int
    prescribed_target_minutes: int
    discipline: str
    weekly_variance_detected: bool
    pre_exam_review_ratio: NotRequired[float]
    variance_note: NotRequired[str]


def evaluate_ebbinghaus_decay(
    subject: types.ExamCatalogSnapshot,
    habit: types.HabitTelemetrySnapshot | None = None,
    *,
    subject_name: str | None = None,
    weekly_study_minutes: int,
    weekly_variance_detected: bool = False,
    variance_note: str | None = None,
) -> types.EvaluatedSignal | None:
    forgotten_errors = subject.reasons_count.get("FORGOTTEN", 0)
    if forgotten_errors < types.EBBINGHAUS_DECAY_MIN_ERRORS:
        return None

    error_rate = (
        forgotten_errors / subject.total_questions
        if subject.total_questions > 0
        else 0.0
    )

    # Calculate review minutes: if daily_review_minutes is available,
    # evaluate the exact 7-day prior window [exam_date - 7 days, exam_date]
    # and the 48-hour window [exam_date - 2 days, exam_date] for this specific exam;
    # otherwise fallback to scalar snapshots.
    if (habit is not None) and (habit.daily_review_minutes):
        prior_7d_start = subject.exam_date - dt.timedelta(days=7)
        pre_exam_start = subject.exam_date - dt.timedelta(
            days=PRE_EXAM_REVIEW_WINDOW_DAYS
        )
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
    two_week_target_minutes = weekly_dosage * 2

    pre_exam_ratio: float | None = (
        round(pre_exam_review_minutes / prior_7d_review_minutes, 4)
        if prior_7d_review_minutes > 0
        else None
    )

    is_computational = is_computational_subject(subject_name)
    discipline_str = "computational" if is_computational else "memorizing"

    # Clinical Scenario A: Severe review deficit in the week leading to exam
    if prior_7d_review_minutes < standard_dosage:
        prescribed_target_minutes = two_week_target_minutes
        target_text = format_prescription_target_text(prescribed_target_minutes)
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
        # ANCHOR_PRE_EXAM_REVIEW is evaluated per exam inside each exam's 48h window, so its
        # target_minutes represents the single-exam dosage (weekly_dosage, 30-90 min).
        prescribed_target_minutes = weekly_dosage
        target_text = format_pre_exam_anchor_target_text(prescribed_target_minutes)
        student_pct = round((pre_exam_ratio or 0.0) * 100.0, 1)
        recommended_pct = 25.0
        headline = "فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها"
        if is_computational:
            action_text = f"انتقال واحدهای مطالعاتی مرور به ۴۸ ساعت پیش از آزمون و بازخوانی فرمول‌ها ({target_text})"
        else:
            action_text = f"انتقال واحدهای مطالعاتی مرور به بازه ۴۸ ساعت پیش از آزمون با روش بازیابی سریع ({target_text})"

        chart = types.ChartPayload(
            chart_type=types.ChartType.RATIO_COMPARISON,
            student_value=student_pct,
            recommended_value=recommended_pct,
            unit="PERCENT",
            labels=(
                "سهم مرور در ۴۸ ساعت قبل از آزمون",
                "حداقل سهم مرور متصل به آزمون",
            ),
            data_points=(student_pct, recommended_pct),
        )
        prescription_type = types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW

    # Clinical Scenario C: Passive review illusion (high review & timely, but forgotten errors dominant)
    else:
        prescribed_target_minutes = two_week_target_minutes
        target_text = format_prescription_target_text(prescribed_target_minutes)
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
        "standard_review_dosage": standard_dosage,
        "forgotten_errors": forgotten_errors,
        "prescribed_target_minutes": prescribed_target_minutes,
        "discipline": discipline_str,
        "weekly_variance_detected": weekly_variance_detected,
    }
    if pre_exam_ratio is not None:
        diag["pre_exam_review_ratio"] = pre_exam_ratio
    if variance_note is not None:
        diag["variance_note"] = variance_note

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
        error_rate=error_rate,
        total_questions=subject.total_questions,
    )


def _resolve_anchor_per_exam_target(candidate: types.EvaluatedSignal) -> int:
    """Converts a candidate signal's dosage into the per-exam 48h anchor unit.

    When pivoting from a 2-week `INCREASE_REVIEW_DOSAGE` candidate to `ANCHOR_PRE_EXAM_REVIEW`,
    extracts the single-week `standard_review_dosage` (or halves `target_minutes`) so the anchor
    prescription never demands a full 2-week dosage inside a single 48h pre-exam window.
    """
    if candidate.prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW:
        return candidate.target_minutes

    raw_standard = candidate.diagnostic_facts.get("standard_review_dosage")
    if (
        isinstance(raw_standard, int)
        and not isinstance(raw_standard, bool)
        and raw_standard > 0
    ):
        return raw_standard

    if candidate.target_minutes > 0:
        return max(15, round(candidate.target_minutes / 2))

    return 0


def _resolve_dosage_two_week_target(candidate: types.EvaluatedSignal) -> int:
    """Converts a candidate signal's dosage into the 2-week cumulative review unit."""
    if candidate.prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW:
        return candidate.target_minutes * 2

    return candidate.target_minutes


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
            weekly_study_minutes=ctx.subject_weekly_minutes,
            weekly_variance_detected=ctx.weekly_variance_detected,
            variance_note=ctx.variance_note,
        )
        return EvaluationOutcome(signal=sig, is_clean=forgotten == 0)

    def adapt(
        self,
        *,
        candidate: types.EvaluatedSignal,
        follow_up: types.ClinicalFollowUpData,
        subject_name: str | None,
    ) -> types.AdaptedPrescription:
        prior_type = follow_up.prior_prescription_type
        prior_compliance = follow_up.compliance_status
        prior_outcome = follow_up.outcome_status
        is_computational = is_computational_subject(subject_name)

        # 1. Tactical Pivot (Complied or Partially Complied with Unresolved Outcome)
        if (
            prior_compliance
            in (
                types.ComplianceStatus.COMPLIED,
                types.ComplianceStatus.PARTIALLY_COMPLIED,
            )
            and prior_outcome is types.OutcomeStatus.UNRESOLVED
        ):
            anchor_target = _resolve_anchor_per_exam_target(candidate)
            anchor_suffix = (
                f" ({format_pre_exam_anchor_target_text(anchor_target)})"
                if anchor_target > 0
                else ""
            )

            if prior_type is types.PrescriptionType.INCREASE_REVIEW_DOSAGE:
                action_text = (
                    (
                        "تغییر استراتژی: لنگر انداختن واحدهای مرور به بازه ۴۸ ساعت پیش از آزمون "
                        f"با تمرکز بر بازخوانی فرمول‌ها و حل مجدد تست‌های نشان‌دار{anchor_suffix}"
                    )
                    if is_computational
                    else (
                        "تغییر استراتژی: لنگر انداختن واحدهای مرور به بازه ۴۸ ساعت پیش از آزمون "
                        f"با بازیابی سریع نکات کلیدی و مرور تست‌های نشان‌دار{anchor_suffix}"
                    )
                )
                return types.AdaptedPrescription(
                    headline="تغییر استراتژی مرور و لنگر انداختن آن به ۴۸ ساعت پیش از آزمون",
                    prescription_type=types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=anchor_target,
                    action_text=action_text,
                    adaptation_reason="PIVOT_DOSAGE_TO_PRE_EXAM_QUESTION_REVIEW",
                )

            if prior_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW:
                action_text = (
                    (
                        "تغییر روش مرور ۴۸ ساعت پیش از آزمون از روخوانی جزوه و پاسخ‌نامه به "
                        f"بازیابی فعال و حل مستقل تست‌های نشان‌دار بدون نگاه به پاسخ{anchor_suffix}"
                    )
                    if is_computational
                    else (
                        "تغییر روش مرور ۴۸ ساعت پیش از آزمون از روخوانی متن به بازیابی فعال "
                        f"با حل تست‌های مروری و یادآوری نکات پیش از دیدن پاسخ{anchor_suffix}"
                    )
                )
                return types.AdaptedPrescription(
                    headline="تغییر روش مرور ۴۸ ساعت پیش از آزمون به بازیابی فعال با حل تست",
                    prescription_type=types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=anchor_target,
                    action_text=action_text,
                    adaptation_reason="PIVOT_PASSIVE_TO_ACTIVE_QUESTION_REVIEW",
                )

        # 2. Micro-Dosing & Empathy (Ignored with Unresolved Outcome)
        if (
            prior_compliance is types.ComplianceStatus.IGNORED
            and prior_outcome is types.OutcomeStatus.UNRESOLVED
        ):
            if prior_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW:
                base_anchor_target = _resolve_anchor_per_exam_target(candidate)
                micro_minutes = max(15, round(base_anchor_target * 0.5))
                target_text = format_pre_exam_anchor_target_text(micro_minutes)
                action_text = (
                    (
                        "بازگشت آرام به ریتم مرور: اختصاص واحدهای کوتاه مرور فرمول‌ها و چند تست نشان‌دار "
                        f"در ۴۸ ساعت پیش از آزمون ({target_text})"
                    )
                    if is_computational
                    else (
                        "بازگشت آرام به ریتم مرور: اختصاص واحدهای کوتاه مرور نکات کلیدی و خلاصه‌ها "
                        f"در ۴۸ ساعت پیش از آزمون ({target_text})"
                    )
                )
            else:
                base_dosage_target = _resolve_dosage_two_week_target(candidate)
                micro_minutes = max(15, round(base_dosage_target * 0.5))
                target_text = format_prescription_target_text(micro_minutes)
                action_text = (
                    (
                        "بازگشت آرام به ریتم مطالعه: مرور سبک با حل چند تست نشان‌دار "
                        f"({target_text})"
                    )
                    if is_computational
                    else (
                        "بازگشت آرام به ریتم مطالعه: مرور سبک نکات کلیدی و مطالب علامت‌دار "
                        f"({target_text})"
                    )
                )
            return types.AdaptedPrescription(
                headline=candidate.headline,
                prescription_type=prior_type,
                target_minutes=micro_minutes,
                action_text=action_text,
                adaptation_reason="MICRO_DOSING_RESTART",
            )

        # 3. Fallback Continuation
        return types.AdaptedPrescription(
            headline=candidate.headline,
            prescription_type=candidate.prescription_type,
            target_minutes=candidate.target_minutes,
            action_text=candidate.action_text,
            adaptation_reason="CONTINUATION",
        )


__all__ = [
    "PRE_EXAM_REVIEW_WINDOW_DAYS",
    "EbbinghausDecayDiagnostics",
    "EbbinghausDecayEvaluator",
    "calculate_prescribed_review_target",
    "evaluate_ebbinghaus_decay",
    "is_computational_subject",
]
