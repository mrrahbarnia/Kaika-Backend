"""Tests for Speed Deficit (Poor Time Management) domain evaluator."""

from src.modules.insight import domain

from .support import make_subject_snapshot


def test_evaluate_speed_deficit_triggered() -> None:
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 3}, subject_weight=2.0
    )

    signal = domain.evaluate_speed_deficit(subject)
    assert signal is not None
    assert signal.category is domain.InsightCategory.BOTTLENECK
    assert signal.pattern_type is domain.PatternType.SPEED_DEFICIT
    assert signal.mark_impact == 3.0
    assert signal.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert signal.target_minutes == 45


def test_evaluate_speed_deficit_difficulty_gap_when_home_pace_is_fast_or_standard() -> (
    None
):
    subject = make_subject_snapshot(reasons_count={"POOR_TIME_MANAGEMENT": 3})
    # Biology standard pace = 60s. Student solved 20 questions in 1000s -> 50s/q (pace_ratio = 0.83 <= 1.0)
    # Fast at home yet lost exam questions to time -> DIFFICULTY_GAP (ADD_TIMED_TESTS with challenging questions)
    summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=15,
        relevant_seconds=1000,
        total_attempted=20,
        total_correct=15,
    )
    signal = domain.evaluate_speed_deficit(
        subject,
        habit_summary=summary,
        subject_name="زیست‌شناسی",
    )
    assert signal is not None
    assert signal.category is domain.InsightCategory.BOTTLENECK
    assert signal.pattern_type is domain.PatternType.SPEED_DEFICIT
    assert signal.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert signal.target_minutes == 45
    assert signal.diagnostic_facts.get("pace_ratio") == 0.83
    assert signal.diagnostic_facts.get("actual_pace_seconds") == 50.0
    assert signal.diagnostic_facts.get("standard_pace_seconds") == 60
    assert signal.diagnostic_facts.get("pace_delta_seconds") == -10.0
    assert signal.diagnostic_facts.get("stepped_target_pace_seconds") is None
    assert (
        signal.headline
        == "تفاوت سطح دشواری تست‌های تمرینی با آزمون و نیاز به تست زمان‌دار چالشی"
    )
    assert (
        "اجرای تست‌های زمان‌دار با سوالات سطح آزمون و چالشی بر اساس زمان استاندارد (60 ثانیه)"
        in signal.action_text
    )

    # Exact boundary: pace_ratio == 1.0 (60s/q on 60s Biology) also maps to DIFFICULTY_GAP
    exact_boundary_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=16,
        relevant_seconds=1200,
        total_attempted=20,
        total_correct=16,
    )
    boundary_signal = domain.evaluate_speed_deficit(
        subject,
        habit_summary=exact_boundary_summary,
        subject_name="زیست‌شناسی",
    )
    assert boundary_signal is not None
    assert boundary_signal.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert boundary_signal.diagnostic_facts.get("pace_ratio") == 1.0
    assert boundary_signal.diagnostic_facts.get("pace_delta_seconds") == 0.0
    assert (
        boundary_signal.headline
        == "تفاوت سطح دشواری تست‌های تمرینی با آزمون و نیاز به تست زمان‌دار چالشی"
    )


def test_speed_deficit_unreported_blocks_triggers_encouragement() -> None:
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 4}, subject_weight=1.0
    )
    # Student completed 3 blocks but reported question counts for only 1 block
    summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=3,
        reported_blocks_count=1,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=5,
        relevant_seconds=300,
    )

    signal = domain.evaluate_speed_deficit(subject, habit_summary=summary)
    assert signal is not None
    assert signal.diagnostic_facts.get("unreported_blocks_count") == 2
    assert signal.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert signal.diagnostic_facts.get("pace_ratio") is None


def test_speed_deficit_low_educational_accuracy_overrules_timed_tests() -> None:
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 5}, subject_weight=1.0
    )
    summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=6,
        relevant_seconds=1800,
        total_attempted=20,
        total_correct=6,
    )

    signal = domain.evaluate_speed_deficit(subject, habit_summary=summary)
    assert signal is not None
    assert (
        signal.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert signal.target_minutes == 90
    assert signal.chart.student_value == 30.0
    assert signal.chart.recommended_value == 50.0
    assert (
        signal.headline
        == "نیاز به تقویت یادگیری مفهومی و تست آموزشی یا تمرینی قبل از تست زمان‌دار"
    )
    assert (
        "تمرکز بر حل تست‌های آموزشی یا تمرینی بدون در نظر گرفتن زمان جهت تثبیت مفاهیم و الگوهای حل"
        in signal.action_text
    )


def test_speed_deficit_tier1_tier2_tier3_classification() -> None:
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 3}, subject_weight=1.0
    )
    # Subject: biology -> standard pace = 60s
    # Case Tier 1: 20 questions in 1400s -> 70s/q (70/60 = 1.17x -> Tier 1)
    tier1_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=16,
        relevant_seconds=1400,
        total_attempted=20,
        total_correct=16,
    )
    sig_t1 = domain.evaluate_speed_deficit(
        subject,
        habit_summary=tier1_summary,
        subject_name="زیست‌شناسی",
    )
    assert sig_t1 is not None
    assert sig_t1.diagnostic_facts.get("pace_ratio") == 1.17
    assert sig_t1.diagnostic_facts.get("pace_delta_seconds") == 10.0
    assert sig_t1.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert sig_t1.target_minutes == 45
    assert sig_t1.headline == "بهبود سرعت تست‌زنی با زمان نقصانی"
    assert (
        "اجرای تست‌های زمان‌دار در واحدهای تستی بر اساس زمان استاندارد (60 ثانیه) و تمرین زمان نقصانی"
        in sig_t1.action_text
    )

    # Case Tier 2: 20 questions in 1800s -> 90s/q (90/60 = 1.50x -> Tier 2)
    tier2_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=16,
        relevant_seconds=1800,
        total_attempted=20,
        total_correct=16,
    )
    sig_t2 = domain.evaluate_speed_deficit(
        subject,
        habit_summary=tier2_summary,
        subject_name="زیست‌شناسی",
    )
    assert sig_t2 is not None
    assert sig_t2.diagnostic_facts.get("pace_ratio") == 1.50
    assert sig_t2.diagnostic_facts.get("pace_delta_seconds") == 30.0
    assert sig_t2.diagnostic_facts.get("stepped_target_pace_seconds") == 75
    assert sig_t2.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert sig_t2.target_minutes == 60
    assert sig_t2.headline == "بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان"
    assert (
        "کاهش پله‌ای زمان حل تست به سمت 75 ثانیه در واحدهای تستی و تمرین استراتژی ضربدر و منها"
        in sig_t2.action_text
    )

    # Case Tier 3 (Memorizing/Descriptive): Biology -> 20 questions in 2400s -> 120s/q (120/60 = 2.0x -> Tier 3)
    tier3_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=16,
        relevant_seconds=2400,
        total_attempted=20,
        total_correct=16,
    )
    sig_t3 = domain.evaluate_speed_deficit(
        subject,
        habit_summary=tier3_summary,
        subject_name="زیست‌شناسی",
    )
    assert sig_t3 is not None
    assert sig_t3.diagnostic_facts.get("pace_ratio") == 2.0
    assert sig_t3.diagnostic_facts.get("pace_delta_seconds") == 60.0
    assert sig_t3.diagnostic_facts.get("discipline") == "memorizing"
    assert (
        sig_t3.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert sig_t3.target_minutes == 90
    assert sig_t3.headline == "چالش جدی در سرعت حل و نیاز به تسلط بر الگوهای تست"
    assert (
        "حل مجموعه‌های تستی با زمان آزاد در واحدهای تستی برای تسلط بر تحلیل نکات، دام‌های تستی و روان‌سازی انتخاب گزینه"
        in sig_t3.action_text
    )

    # Case Tier 3 (Computational): Physics (80s standard) -> 20 questions in 3200s -> 160s/q (2.0x -> Tier 3)
    tier3_comp_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=16,
        relevant_seconds=3200,
        total_attempted=20,
        total_correct=16,
    )
    sig_t3_comp = domain.evaluate_speed_deficit(
        subject,
        habit_summary=tier3_comp_summary,
        subject_name="فیزیک",
    )
    assert sig_t3_comp is not None
    assert sig_t3_comp.diagnostic_facts.get("pace_ratio") == 2.0
    assert sig_t3_comp.diagnostic_facts.get("discipline") == "computational"
    assert (
        sig_t3_comp.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert (
        "حل مجموعه‌های تستی با زمان آزاد در واحدهای تستی برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات"
        in sig_t3_comp.action_text
    )


def test_speed_deficit_foundational_mastery_progression_with_previous_prescription() -> (
    None
):
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 3}, subject_weight=1.0
    )
    # Student had pending STRENGTHEN_FOUNDATIONAL_PRACTICE.
    # Educational: 20 attempted, 18 correct (90%).
    # Timed/Practice: 20 attempted, 8 correct (40%).
    # Total attempted = 40, total correct = 26 -> Overall accuracy = 26/40 = 65.0% >= 50%
    # Relevant timing: 20 questions in 1600s -> 80s/q on 60s Biology (pace ratio 1.33x -> Tier 2)
    summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=3,
        reported_blocks_count=3,
        educational_attempted=20,
        educational_correct=18,
        relevant_attempted=20,
        relevant_correct=8,
        relevant_seconds=1600,
        total_attempted=40,
        total_correct=26,
    )

    # 1. When pending_prescriptions contains STRENGTHEN_FOUNDATIONAL_PRACTICE,
    # combined 65.0% passes foundational gate!
    # Evaluates pace: 80s/60s = 1.33x -> Tier 2 ADD_TIMED_TESTS!
    sig_passed = domain.evaluate_speed_deficit(
        subject,
        habit_summary=summary,
        subject_name="زیست‌شناسی",
        pending_prescriptions=[
            domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
        ],
    )
    assert sig_passed is not None
    assert sig_passed.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert sig_passed.diagnostic_facts.get("pace_ratio") == 1.33

    # 2. But if overall accuracy was still < 50% (e.g. total 10 correct out of 30 = 33.3%),
    # STRENGTHEN_FOUNDATIONAL_PRACTICE is continued.
    low_overall_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=3,
        reported_blocks_count=3,
        educational_attempted=10,
        educational_correct=6,
        relevant_attempted=20,
        relevant_correct=4,
        relevant_seconds=1600,
        total_attempted=30,
        total_correct=10,
    )
    sig_continued = domain.evaluate_speed_deficit(
        subject,
        habit_summary=low_overall_summary,
        subject_name="زیست‌شناسی",
        pending_prescriptions=[
            domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
        ],
    )
    assert sig_continued is not None
    assert (
        sig_continued.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert sig_continued.chart.student_value == 33.3
    assert (
        sig_continued.headline == "استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی"
    )
    assert sig_continued.chart.labels[0] == "درصد پاسخ درست کل در تست‌های این درس"
    assert (
        sig_continued.headline == "استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی"
    )
    assert sig_continued.chart.labels[0] == "درصد پاسخ درست کل در تست‌های این درس"

    # 3. Verify end-to-end evaluation via evaluate_signals
    signals_e2e = domain.evaluate_signals(
        habits=[],
        snapshots={subject.catalog_id: subject},
        habit_summaries={subject.catalog_id: summary},
        catalog_names={subject.catalog_id: ("زیست‌شناسی", None)},
        pending_prescriptions_by_catalog={
            subject.catalog_id: [
                domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            ]
        },
    )
    speed_sigs = [
        s for s in signals_e2e if s.pattern_type is domain.PatternType.SPEED_DEFICIT
    ]
    assert len(speed_sigs) == 1
    assert speed_sigs[0].prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS


def test_speed_deficit_foundational_gate_counts_all_modes_and_requires_20_questions() -> (
    None
):
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 4}, subject_weight=1.0
    )

    # First-time detection (no pending prescriptions) must count EDUCATIONAL alongside TIMED/PRACTICE/EXAM:
    # 12 educational (3 correct) + 10 timed (5 correct) -> 22 total attempted, 8 correct (36.4% < 50%)
    first_time_all_modes = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=12,
        educational_correct=3,
        relevant_attempted=10,
        relevant_correct=5,
        relevant_seconds=900,
        total_attempted=22,
        total_correct=8,
    )
    sig_first = domain.evaluate_speed_deficit(
        subject,
        habit_summary=first_time_all_modes,
        subject_name="زیست‌شناسی",
    )
    assert sig_first is not None
    assert (
        sig_first.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert sig_first.chart.student_value == 36.4
    assert sig_first.chart.labels[0] == "درصد پاسخ درست کل در تست‌های این درس"
    assert (
        sig_first.headline
        == "نیاز به تقویت یادگیری مفهومی و تست آموزشی یا تمرینی قبل از تست زمان‌دار"
    )

    # Uniform 20-question threshold applies even when STRENGTHEN_FOUNDATIONAL_PRACTICE is already pending:
    # 15 total attempted (< 20) with 33.3% accuracy does NOT trigger foundational gate -> falls through to fallback
    below_threshold_active = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=10,
        educational_correct=3,
        relevant_attempted=5,
        relevant_correct=2,
        relevant_seconds=450,
        total_attempted=15,
        total_correct=5,
    )
    sig_below = domain.evaluate_speed_deficit(
        subject,
        habit_summary=below_threshold_active,
        subject_name="زیست‌شناسی",
        pending_prescriptions=[
            domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
        ],
    )
    assert sig_below is not None
    assert sig_below.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert sig_below.diagnostic_facts.get("foundational_accuracy") is None
    assert sig_below.diagnostic_facts.get("pace_ratio") is None


def test_speed_deficit_educational_only_high_accuracy_falls_back_to_timed_tests() -> (
    None
):
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 4}, subject_weight=1.0
    )
    # 25 educational questions (20 correct = 80% >= 50%), 0 timed/practice/exam questions
    # EDUCATIONAL is excluded from pace (relevant_attempted=0, relevant_seconds=0),
    # so the student passes the foundational gate and receives fallback ADD_TIMED_TESTS.
    educational_only_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=25,
        educational_correct=20,
        relevant_attempted=0,
        relevant_correct=0,
        relevant_seconds=0,
        total_attempted=25,
        total_correct=20,
    )
    sig = domain.evaluate_speed_deficit(
        subject,
        habit_summary=educational_only_summary,
        subject_name="ریاضی",
    )
    assert sig is not None
    assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert sig.diagnostic_facts.get("foundational_accuracy") is None
    assert sig.diagnostic_facts.get("pace_ratio") is None
    assert sig.diagnostic_facts.get("actual_pace_seconds") is None
