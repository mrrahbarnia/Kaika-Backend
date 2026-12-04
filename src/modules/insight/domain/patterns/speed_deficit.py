from typing import Literal, NotRequired, TypedDict, cast

from .. import types
from ..types import AcademicTrack
from .base import (
    EvaluationContext,
    EvaluationOutcome,
    format_prescription_target_text,
    is_computational_subject,
)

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
    time_management_errors: int
    unreported_blocks_count: int
    standard_pace_seconds: int
    prescribed_target_minutes: int
    discipline: Literal["computational", "memorizing"]
    total_attempted_questions: NotRequired[int]
    pace_ratio: NotRequired[float]
    actual_pace_seconds: NotRequired[float]
    pace_delta_seconds: NotRequired[float]
    stepped_target_pace_seconds: NotRequired[int]
    foundational_accuracy: NotRequired[float]


type SpeedDeficitTier = Literal["foundational", "tier_1", "tier_2", "tier_3"]


def calculate_prescribed_target_minutes(
    tier: SpeedDeficitTier, weekly_study_minutes: int
) -> int:
    """Calculates prescribed target minutes proportionally based on the student's
    weekly study time in this subject, rounded to 15-minute increments.
    """
    if tier == "tier_1":
        # Tier 1: ~20% of weekly subject time, bounded [30, 90], default 45
        raw = 0.20 * weekly_study_minutes if weekly_study_minutes > 0 else 45.0
        clamped = max(30, min(90, round(raw)))

        return max(30, int(round(clamped / 15.0) * 15))
    if tier == "tier_2":
        # Tier 2: ~30% of weekly subject time, bounded [45, 120], default 60
        raw = 0.30 * weekly_study_minutes if weekly_study_minutes > 0 else 60.0
        clamped = max(45, min(120, round(raw)))

        return max(45, int(round(clamped / 15.0) * 15))

    # Tier 3 & Foundational Gate: ~35% of weekly subject time, bounded [60, 150], default 90
    raw = 0.35 * weekly_study_minutes if weekly_study_minutes > 0 else 90.0
    clamped = max(60, min(150, round(raw)))

    return max(60, int(round(clamped / 15.0) * 15))


def evaluate_speed_deficit(
    subject: types.ExamCatalogSnapshot,
    *,
    habit_summary: types.QuestionBlockTelemetrySummary | None = None,
    grade_ordinal: int | None = None,
    track_code: AcademicTrack | None = None,
    subject_name: str | None = None,
    subject_weekly_minutes: int = 0,
) -> types.EvaluatedSignal | None:
    time_management_errors = subject.reasons_count.get("POOR_TIME_MANAGEMENT", 0)
    if time_management_errors < types.SPEED_DEFICIT_MIN_ERRORS:
        return None

    error_rate = (
        time_management_errors / subject.total_questions
        if subject.total_questions > 0
        else 0.0
    )

    mark_impact = float(time_management_errors)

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
    is_computational = is_computational_subject(subject_name)
    discipline_str: Literal["computational", "memorizing"] = (
        "computational" if is_computational else "memorizing"
    )

    total_attempted = habit_summary.total_attempted if habit_summary is not None else 0

    # 1. Foundational Mastery Gate (< 50% accuracy across all question modes)
    if habit_summary is not None and total_attempted >= 20:
        overall_acc = habit_summary.total_correct / total_attempted
        if overall_acc < 0.50:
            student_acc = round(overall_acc * 100, 1)
            recommended_acc = 50.0
            target_minutes = calculate_prescribed_target_minutes(
                "foundational", subject_weekly_minutes
            )
            diag_foundational: SpeedDeficitDiagnostics = {
                "time_management_errors": time_management_errors,
                "unreported_blocks_count": unreported_blocks,
                "standard_pace_seconds": standard_pace,
                "prescribed_target_minutes": target_minutes,
                "total_attempted_questions": total_attempted,
                "foundational_accuracy": student_acc,
                "discipline": discipline_str,
            }
            headline = (
                "نیاز به تقویت یادگیری مفهومی و تست آموزشی یا تمرینی قبل از تست زمان‌دار"
            )
            action_text = (
                "تمرکز بر حل تست‌های آموزشی یا تمرینی بدون در نظر گرفتن زمان جهت تثبیت مفاهیم و الگوهای حل "
                f"({format_prescription_target_text(target_minutes)})"
            )
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline=headline,
                chart=types.ChartPayload(
                    chart_type=types.ChartType.RATIO_COMPARISON,
                    student_value=student_acc,
                    recommended_value=recommended_acc,
                    unit="PERCENT",
                    labels=(
                        "درصد پاسخ درست کل در تست‌های این درس",
                        "حداقل درصد تسلط پیشنهادی",
                    ),
                    data_points=(student_acc, recommended_acc),
                ),
                prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                action_text=action_text,
                target_minutes=target_minutes,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_foundational),
                error_rate=error_rate,
                total_questions=subject.total_questions,
            )

    # 2. Granular Speed / Pace Evaluation across active test-solving modes (TIMED, PRACTICE, EXAM; excluding EDUCATIONAL and REVIEW)
    relevant_attempted = (
        habit_summary.relevant_attempted if habit_summary is not None else 0
    )
    relevant_seconds = (
        habit_summary.relevant_seconds if habit_summary is not None else 0
    )

    if relevant_attempted >= 20 and relevant_seconds > 0:
        actual_pace = round(relevant_seconds / relevant_attempted, 1)
        pace_ratio = round(actual_pace / standard_pace, 2)
        pace_delta = round(actual_pace - standard_pace, 1)

        if pace_ratio <= 1.0:
            # Difficulty Gap: Fast/standard pace at home (<= 1.0x), yet lost exam questions to time.
            # Indicates home practice questions are likely easier/less complex than real exam questions.
            target_minutes = calculate_prescribed_target_minutes(
                "tier_1", subject_weekly_minutes
            )
            diag_diff_gap: SpeedDeficitDiagnostics = {
                "time_management_errors": time_management_errors,
                "unreported_blocks_count": unreported_blocks,
                "pace_ratio": pace_ratio,
                "standard_pace_seconds": standard_pace,
                "actual_pace_seconds": actual_pace,
                "pace_delta_seconds": pace_delta,
                "prescribed_target_minutes": target_minutes,
                "discipline": discipline_str,
            }
            if total_attempted > 0:
                diag_diff_gap["total_attempted_questions"] = total_attempted
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline="تفاوت سطح دشواری تست‌های تمرینی با آزمون و نیاز به تست زمان‌دار چالشی",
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
                action_text=(
                    f"اجرای تست‌های زمان‌دار با سوالات سطح آزمون و چالشی بر اساس زمان استاندارد ({standard_pace} ثانیه) "
                    f"({format_prescription_target_text(target_minutes)})"
                ),
                target_minutes=target_minutes,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_diff_gap),
                error_rate=error_rate,
                total_questions=subject.total_questions,
            )

        if pace_ratio <= 1.30:
            # Tier 1: Minor Pace Deficit (1.0x to 1.3x)
            target_minutes = calculate_prescribed_target_minutes(
                "tier_1", subject_weekly_minutes
            )
            diag_t1: SpeedDeficitDiagnostics = {
                "time_management_errors": time_management_errors,
                "unreported_blocks_count": unreported_blocks,
                "pace_ratio": pace_ratio,
                "standard_pace_seconds": standard_pace,
                "actual_pace_seconds": actual_pace,
                "pace_delta_seconds": pace_delta,
                "prescribed_target_minutes": target_minutes,
                "discipline": discipline_str,
            }
            if total_attempted > 0:
                diag_t1["total_attempted_questions"] = total_attempted
            return types.EvaluatedSignal(
                category=types.InsightCategory.BOTTLENECK,
                pattern_type=types.PatternType.SPEED_DEFICIT,
                catalog_id=subject.catalog_id,
                mark_impact=mark_impact,
                headline="بهبود سرعت تست‌زنی با زمان نقصانی",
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
                action_text=(
                    f"اجرای تست‌های زمان‌دار در واحدهای تستی بر اساس زمان استاندارد ({standard_pace} ثانیه) و تمرین زمان نقصانی "
                    f"({format_prescription_target_text(target_minutes)})"
                ),
                target_minutes=target_minutes,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_t1),
                error_rate=error_rate,
                total_questions=subject.total_questions,
            )
        elif pace_ratio <= 1.70:
            # Tier 2: Moderate Pace Deficit (1.3x to 1.7x)
            stepped_target = int(round(standard_pace * 1.25, 0))
            target_minutes = calculate_prescribed_target_minutes(
                "tier_2", subject_weekly_minutes
            )
            diag_t2: SpeedDeficitDiagnostics = {
                "time_management_errors": time_management_errors,
                "unreported_blocks_count": unreported_blocks,
                "pace_ratio": pace_ratio,
                "standard_pace_seconds": standard_pace,
                "actual_pace_seconds": actual_pace,
                "pace_delta_seconds": pace_delta,
                "stepped_target_pace_seconds": stepped_target,
                "prescribed_target_minutes": target_minutes,
                "discipline": discipline_str,
            }
            if total_attempted > 0:
                diag_t2["total_attempted_questions"] = total_attempted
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
                action_text=(
                    f"کاهش پله‌ای زمان حل تست به سمت {stepped_target} ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها "
                    f"({format_prescription_target_text(target_minutes)})"
                ),
                target_minutes=target_minutes,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_t2),
                error_rate=error_rate,
                total_questions=subject.total_questions,
            )
        else:
            # Tier 3: Severe Pace Deficit (> 1.7x)
            target_minutes = calculate_prescribed_target_minutes(
                "tier_3", subject_weekly_minutes
            )
            diag_t3: SpeedDeficitDiagnostics = {
                "time_management_errors": time_management_errors,
                "unreported_blocks_count": unreported_blocks,
                "pace_ratio": pace_ratio,
                "standard_pace_seconds": standard_pace,
                "actual_pace_seconds": actual_pace,
                "pace_delta_seconds": pace_delta,
                "prescribed_target_minutes": target_minutes,
                "discipline": discipline_str,
            }
            if total_attempted > 0:
                diag_t3["total_attempted_questions"] = total_attempted
            target_text = format_prescription_target_text(target_minutes)
            if is_computational:
                tier3_action_text = (
                    "حل مجموعه‌های تستی با زمان آزاد در واحدهای تستی برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات "
                    f"({target_text})"
                )
            else:
                tier3_action_text = (
                    "حل مجموعه‌های تستی با زمان آزاد در واحدهای تستی برای تسلط بر تحلیل نکات، دام‌های تستی و روان‌سازی انتخاب گزینه "
                    f"({target_text})"
                )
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
                action_text=tier3_action_text,
                target_minutes=target_minutes,
                diagnostic_facts=cast(types.DiagnosticFacts, diag_t3),
                error_rate=error_rate,
                total_questions=subject.total_questions,
            )

    # 3. Default Fallback (Insufficient reports or < 20 attempted questions)
    target_minutes = calculate_prescribed_target_minutes(
        "tier_1", subject_weekly_minutes
    )
    diag_fallback: SpeedDeficitDiagnostics = {
        "time_management_errors": time_management_errors,
        "unreported_blocks_count": unreported_blocks,
        "standard_pace_seconds": standard_pace,
        "prescribed_target_minutes": target_minutes,
        "discipline": discipline_str,
    }
    if total_attempted > 0:
        diag_fallback["total_attempted_questions"] = total_attempted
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
        action_text=(
            "ثبت دقیق گزارش واحدهای تستی در برنامه و "
            f"{format_prescription_target_text(target_minutes)} به تست‌های زمان‌دار"
        ),
        target_minutes=target_minutes,
        diagnostic_facts=cast(types.DiagnosticFacts, diag_fallback),
        error_rate=error_rate,
        total_questions=subject.total_questions,
    )


class SpeedDeficitEvaluator:
    @property
    def pattern_type(self) -> types.PatternType:
        return types.PatternType.SPEED_DEFICIT

    def evaluate(self, ctx: EvaluationContext) -> EvaluationOutcome:
        time_errors = ctx.snapshot.reasons_count.get("POOR_TIME_MANAGEMENT", 0)
        sig = evaluate_speed_deficit(
            ctx.snapshot,
            habit_summary=ctx.habit_summary,
            grade_ordinal=ctx.grade_ordinal,
            track_code=ctx.track_code,
            subject_name=ctx.subject_name,
            subject_weekly_minutes=ctx.subject_weekly_minutes,
        )
        return EvaluationOutcome(signal=sig, is_clean=time_errors == 0)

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
        target_suffix = (
            f" ({format_prescription_target_text(candidate.target_minutes)})"
            if candidate.target_minutes > 0
            else ""
        )

        # 1. Tactical Pivot / Deepen Focus (Complied or Partially Complied with Unresolved Outcome)
        if (
            prior_compliance
            in (
                types.ComplianceStatus.COMPLIED,
                types.ComplianceStatus.PARTIALLY_COMPLIED,
            )
            and prior_outcome is types.OutcomeStatus.UNRESOLVED
        ):
            if prior_type is types.PrescriptionType.ADD_TIMED_TESTS:
                action_text = (
                    f"تغییر استراتژی به تمرین آموزشی بدون زمان: تسلط بر تیپ‌بندی و افزایش دقت و روان‌سازی محاسبات{target_suffix}"
                    if is_computational
                    else f"تغییر استراتژی به تست‌زنی آموزشی بدون زمان: تحلیل عمیق صورت سوال، شناسایی دام‌ها و روان‌سازی گزینه‌ها{target_suffix}"
                )
                return types.AdaptedPrescription(
                    headline="تغییر استراتژی به تقویت تسلط مفهومی و حل تست بدون زمان",
                    prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                    target_minutes=candidate.target_minutes,
                    action_text=action_text,
                    adaptation_reason="PIVOT_TIMED_TO_FOUNDATION",
                )

            if prior_type is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE:
                raw_attempted = candidate.diagnostic_facts.get(
                    "total_attempted_questions"
                )
                total_attempted = (
                    raw_attempted
                    if isinstance(raw_attempted, int)
                    and not isinstance(raw_attempted, bool)
                    else 0
                )
                # Graduate to ADD_TIMED_TESTS only when foundational mastery is actually verified:
                # either evaluated pace telemetry landed in Difficulty Gap / Tier 1 / Tier 2 (pace_ratio present),
                # or the student passed the >= 20 question accuracy gate (>= 50%) via untimed educational blocks.
                # Unverified blind fallbacks (< 20 reported questions and no pace_ratio) stay in foundational mode.
                has_verified_mastery = (
                    candidate.prescription_type
                    is types.PrescriptionType.ADD_TIMED_TESTS
                    and (
                        candidate.diagnostic_facts.get("pace_ratio") is not None
                        or total_attempted >= 20
                    )
                )
                if has_verified_mastery:
                    return types.AdaptedPrescription(
                        headline="عبور از مرحله پایه‌ای و ورود به بهبود سرعت تست‌زنی",
                        prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
                        target_minutes=candidate.target_minutes,
                        action_text=candidate.action_text,
                        adaptation_reason="GRADUATE_FOUNDATION_TO_TIMED",
                    )

                action_text = (
                    f"استمرار تمرین مفهومی با تمرکز اختصاصی بر روان‌سازی محاسبات ذهنی و دسته‌بندی تیپ سوالات دشوار{target_suffix}"
                    if is_computational
                    else f"استمرار تمرین مفهومی با تمرکز بر ریشه‌یابی دام‌های پرتکرار آزمون و تقویت تکنیک رد گزینه{target_suffix}"
                )
                return types.AdaptedPrescription(
                    headline="استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی",
                    prescription_type=types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
                    target_minutes=candidate.target_minutes,
                    action_text=action_text,
                    adaptation_reason="MAINTAIN_FOUNDATION_DEEPEN_FOCUS",
                )

        # 2. Micro-Dosing & Empathy (Ignored with Unresolved Outcome)
        if (
            prior_compliance is types.ComplianceStatus.IGNORED
            and prior_outcome is types.OutcomeStatus.UNRESOLVED
        ):
            micro_minutes = max(15, round(candidate.target_minutes * 0.5))
            # Respect the Foundational Mastery Gate / Tier 3 safety guard even during micro-dosing
            effective_prescription_type = (
                types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
                if candidate.prescription_type
                is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
                else prior_type
            )
            target_text = format_prescription_target_text(micro_minutes)
            if (
                effective_prescription_type
                is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            ):
                action_text = (
                    "همراهی دوباره با گام‌های کوچک و دست‌یافتنی: حل واحدهای کوتاه تست آموزشی بدون فشار زمان "
                    f"({target_text})"
                )
            else:
                action_text = (
                    "شروع دوباره با گام‌های سبک و بدون فشار: اجرای واحدهای کوتاه تمرین زمان‌دار "
                    f"({target_text})"
                )

            return types.AdaptedPrescription(
                headline=candidate.headline,
                prescription_type=effective_prescription_type,
                target_minutes=micro_minutes,
                action_text=action_text,
                adaptation_reason="MICRO_DOSING_RESTART",
            )

        # 3. Fallback Continuation
        headline = (
            "استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی"
            if (
                prior_type is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
                and candidate.prescription_type
                is types.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            else candidate.headline
        )
        return types.AdaptedPrescription(
            headline=headline,
            prescription_type=candidate.prescription_type,
            target_minutes=candidate.target_minutes,
            action_text=candidate.action_text,
            adaptation_reason="CONTINUATION",
        )
