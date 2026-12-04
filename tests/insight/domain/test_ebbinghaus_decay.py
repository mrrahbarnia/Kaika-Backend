"""Tests for Ebbinghaus Decay (Memory & Retention) domain evaluator."""

from datetime import date
from uuid import uuid4

from src.modules.insight import domain

from .support import make_habit_snapshot, make_subject_snapshot


def test_evaluate_ebbinghaus_decay_triggered() -> None:
    subject = make_subject_snapshot(reasons_count={"FORGOTTEN": 4})
    habit = make_habit_snapshot(review_minutes=15)  # < 45 min

    signal = domain.evaluate_ebbinghaus_decay(subject, habit, weekly_study_minutes=0)
    assert signal is not None
    assert signal.category is domain.InsightCategory.BOTTLENECK
    assert signal.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    assert signal.mark_impact == 4.0
    assert signal.prescription_type is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE


def test_evaluate_ebbinghaus_decay_minimum_threshold() -> None:
    # 1 error is below the >= 2 noise floor threshold
    subject_minor = make_subject_snapshot(reasons_count={"FORGOTTEN": 1})
    habit = make_habit_snapshot(review_minutes=15)
    assert (
        domain.evaluate_ebbinghaus_decay(subject_minor, habit, weekly_study_minutes=0)
        is None
    )

    # >= 2 FORGOTTEN errors still triggers regardless of other mistake counts;
    # cross-pattern prioritization is delegated to curate_primary_bottlenecks_per_catalog
    subject_with_other_causes = make_subject_snapshot(
        reasons_count={
            "TIME_SHORTAGE": 5,
            "SOLVING_OR_CALCULATION_ERROR": 4,
            "FORGOTTEN": 2,
        }
    )
    sig = domain.evaluate_ebbinghaus_decay(
        subject_with_other_causes, habit, weekly_study_minutes=0
    )
    assert sig is not None
    assert sig.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    assert sig.mark_impact == 2.0


def test_evaluate_ebbinghaus_decay_scenario_a_severe_deficit() -> None:
    subject = make_subject_snapshot(reasons_count={"FORGOTTEN": 4})
    habit = make_habit_snapshot(review_minutes=15)  # < 45 min standard dosage

    signal = domain.evaluate_ebbinghaus_decay(
        subject, habit, subject_name="زیست‌شناسی", weekly_study_minutes=250
    )
    assert signal is not None
    assert signal.headline == "افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون"
    assert signal.chart.chart_type is domain.ChartType.RATIO_COMPARISON
    assert signal.chart.unit == "MINUTES"
    assert "افزایش واحدهای مطالعاتی مرور" in signal.action_text
    assert signal.diagnostic_facts["discipline"] == "memorizing"


def test_evaluate_ebbinghaus_decay_scenario_b_premature_decay() -> None:
    subject = make_subject_snapshot(reasons_count={"FORGOTTEN": 3})
    # Adequate overall review (60 min >= 45 min), but only 10 min (16.7% < 25%) in 48h pre-exam window
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=subject.catalog_id,
        planned_minutes=120,
        actual_minutes=110,
        study_minutes=60,
        review_minutes=60,
        video_minutes=0,
        timed_question_minutes=10,
        practice_question_minutes=20,
        pre_exam_review_minutes=10,
    )

    signal = domain.evaluate_ebbinghaus_decay(
        subject, habit, subject_name="حسابان", weekly_study_minutes=0
    )
    assert signal is not None
    assert signal.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    assert signal.target_minutes == 45
    assert signal.diagnostic_facts["prescribed_target_minutes"] == 45
    assert signal.headline == "فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها"
    assert signal.chart.unit == "PERCENT"
    assert signal.chart.student_value == 16.7
    assert signal.chart.labels == (
        "سهم مرور در ۴۸ ساعت قبل از آزمون",
        "حداقل سهم مرور متصل به آزمون",
    )
    assert "انتقال واحدهای مطالعاتی مرور به ۴۸ ساعت پیش از آزمون" in signal.action_text
    assert domain.format_pre_exam_anchor_target_text(45) in signal.action_text
    assert signal.diagnostic_facts["discipline"] == "computational"


def test_evaluate_ebbinghaus_decay_scenario_c_passive_re_reading() -> None:
    subject = make_subject_snapshot(reasons_count={"FORGOTTEN": 4})
    # High review (75 min) AND timely (45 min in 48h window = 60% >= 25%), yet forgot 4 questions
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=subject.catalog_id,
        planned_minutes=150,
        actual_minutes=140,
        study_minutes=70,
        review_minutes=75,
        video_minutes=0,
        timed_question_minutes=10,
        practice_question_minutes=20,
        pre_exam_review_minutes=45,
    )

    # Computational discipline
    signal_math = domain.evaluate_ebbinghaus_decay(
        subject, habit, subject_name="ریاضی دوازدهم", weekly_study_minutes=0
    )
    assert signal_math is not None
    assert signal_math.headline == "نیاز به تغییر روش مرور از روخوانی به بازیابی فعال"
    assert "حل مستقل تیپ‌تست‌های کلیدی" in signal_math.action_text

    # Memorizing discipline
    signal_bio = domain.evaluate_ebbinghaus_decay(
        subject, habit, subject_name="زیست‌شناسی", weekly_study_minutes=0
    )
    assert signal_bio is not None
    assert signal_bio.headline == "نیاز به تغییر روش مرور از روخوانی به بازیابی فعال"
    assert "جایگزینی روخوانی با بازیابی فعال" in signal_bio.action_text


def test_calculate_prescribed_review_target_dosage() -> None:
    # Zero minutes defaults to 45
    assert domain.calculate_prescribed_review_target(0) == 45
    # Small study volume clamps to minimum 30
    assert domain.calculate_prescribed_review_target(100) == 30
    # 300 * 0.18 = 54 -> rounds to 60 (15-min increments)
    assert domain.calculate_prescribed_review_target(300) == 60
    # Large volume clamps to maximum 90
    assert domain.calculate_prescribed_review_target(800) == 90


def test_is_computational_subject() -> None:
    assert domain.is_computational_subject("ریاضیات تجربی") is True
    assert domain.is_computational_subject("حسابان پیشرفته") is True
    assert domain.is_computational_subject("فیزیک دوازدهم") is True
    assert domain.is_computational_subject("هندسه تحلیلی") is True
    assert domain.is_computational_subject("گسسته") is True
    assert domain.is_computational_subject("زیست‌شناسی ۳") is False
    assert domain.is_computational_subject("شیمی دهم") is False
    assert domain.is_computational_subject("عربی و معارف") is False
    assert domain.is_computational_subject(None) is False


def test_ebbinghaus_decay_multi_exam_timeline_per_exam_window() -> None:
    cat_id = domain.CatalogId(uuid4())
    exam1_date = date(2026, 10, 8)
    exam2_date = date(2026, 10, 13)

    # Exam 1 on Day 8: 3 forgotten errors
    snap1 = make_subject_snapshot(
        catalog_id=cat_id,
        exam_title="آزمون سنجش ۱",
        reasons_count={"FORGOTTEN": 3},
        exam_date=exam1_date,
    )

    # Exam 2 on Day 13: 0 forgotten errors (clean performance)
    snap2 = make_subject_snapshot(
        catalog_id=cat_id,
        exam_title="آزمون جامع ۲",
        reasons_count={"FORGOTTEN": 0},
        exam_date=exam2_date,
    )

    # Habit telemetry:
    # Total review: 70 min
    # Day 2: 40 min (Review took place 6 days before Exam 1; outside the 48h window [Oct 6, Oct 8])
    # Day 11: 30 min (In the 48h window [Oct 11, Oct 13] for Exam 2)
    daily_reviews: dict[date, int] = {
        date(2026, 10, 2): 40,
        date(2026, 10, 11): 30,
    }
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=cat_id,
        planned_minutes=140,
        actual_minutes=130,
        study_minutes=60,
        review_minutes=70,
        video_minutes=0,
        timed_question_minutes=10,
        practice_question_minutes=20,
        daily_review_minutes=daily_reviews,
    )

    signals = domain.detect_pattern_signals(
        habits=[habit],
        snapshots={cat_id: [snap1, snap2]},
        habit_summaries={},
        catalog_names={cat_id: ("زیست‌شناسی", None)},
        period_days=14,
    )

    ebbinghaus_signals = [
        s for s in signals if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    ]
    assert len(ebbinghaus_signals) == 1
    sig = ebbinghaus_signals[0]
    # Exam 1 triggered because its 48h window [Oct 6, Oct 8] had 0 review minutes
    assert sig.triggered_exams == ("آزمون سنجش ۱",)
    # Exam 2 was clean
    assert sig.clean_exams == ("آزمون جامع ۲",)
    # Stability across multi-exam timeline is FLUCTUATING with IMPROVING trajectory
    # Per-exam anchor target (30m) consolidates by 50% with 15m anchor floor
    assert sig.stability is domain.PatternStability.FLUCTUATING
    assert sig.diagnostic_facts.get("intra_period_trend") == (
        domain.IntraPeriodTrend.IMPROVING.value
    )
    assert sig.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    assert sig.target_minutes == 15
    assert "تثبیت روند رو به بهبود اخیر" in sig.action_text
    assert domain.format_pre_exam_anchor_target_text(15) in sig.action_text


def test_ebbinghaus_decay_prior_7d_review_horizon() -> None:
    cat_id = domain.CatalogId(uuid4())
    exam_date = date(2026, 10, 8)

    snap = make_subject_snapshot(
        catalog_id=cat_id,
        exam_title="آزمون سنجش",
        reasons_count={"FORGOTTEN": 3},
        exam_date=exam_date,
    )

    # Telemetry:
    # Day 2 (within 7 days prior: [Oct 1, Oct 8]): 40 min review
    # Day 10 (after Exam on Oct 8): 60 min review (must NOT leak into Exam's prior 7d review)
    daily_reviews = {
        date(2026, 10, 2): 40,
        date(2026, 10, 10): 60,
    }
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=cat_id,
        planned_minutes=150,
        actual_minutes=140,
        study_minutes=60,
        review_minutes=100,  # Total across all 14 days
        video_minutes=0,
        timed_question_minutes=10,
        practice_question_minutes=20,
        daily_review_minutes=daily_reviews,
    )

    signal = domain.evaluate_ebbinghaus_decay(snap, habit, weekly_study_minutes=250)
    assert signal is not None
    # Standard dosage for 250 min weekly study = round(250 * 0.18 / 15) * 15 = 45 min
    # Prior 7d review was 40 min (< 45 min standard dosage) -> triggers Scenario A
    assert signal.headline == "افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون"
    assert signal.diagnostic_facts["prior_7d_review_minutes"] == 40
    # Day 10's 60 min review did not leak
    assert signal.diagnostic_facts["prior_7d_review_minutes"] != 100


def test_ebbinghaus_decay_48h_pre_exam_window_boundary() -> None:
    """Verifies the exact 48h pre-exam window [exam_date - 2 days, exam_date].

    Review logged 3 days before the exam (72h mark) is excluded from pre_exam_review_minutes,
    while review logged 2 days before the exam (48h mark) is included.
    """
    cat_id = domain.CatalogId(uuid4())
    exam_date = date(2026, 10, 10)
    snap = make_subject_snapshot(
        catalog_id=cat_id,
        exam_title="آزمون سنجش",
        reasons_count={"FORGOTTEN": 3},
        exam_date=exam_date,
    )

    # Oct 7 is 3 days prior (outside 48h window [Oct 8, Oct 10]); Oct 8 is 2 days prior (inside 48h window)
    daily_reviews: dict[date, int] = {
        date(2026, 10, 7): 50,
        date(2026, 10, 8): 10,
    }
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=cat_id,
        planned_minutes=150,
        actual_minutes=140,
        study_minutes=80,
        review_minutes=60,
        video_minutes=0,
        timed_question_minutes=0,
        practice_question_minutes=0,
        daily_review_minutes=daily_reviews,
    )

    signal = domain.evaluate_ebbinghaus_decay(
        snap, habit, subject_name="زیست‌شناسی", weekly_study_minutes=200
    )
    assert signal is not None
    # Prior 7d review = 60 >= standard dosage (30); 48h pre-exam review = 10 -> ratio 10/60 = 0.1667 < 0.25
    assert signal.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    assert signal.diagnostic_facts["prior_7d_review_minutes"] == 60
    assert signal.diagnostic_facts["pre_exam_review_minutes"] == 10
    assert signal.diagnostic_facts["pre_exam_review_ratio"] == 0.1667
