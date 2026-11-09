"""Tests for domain rules, two-week variance, and curation policies."""

from datetime import date
from uuid import uuid4

from src.modules.insight import domain


def test_curate_primary_bottlenecks_per_catalog_frequency_dominance() -> None:
    cat_math = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    sig_speed = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=8.0,
        headline="مدیریت زمان در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 8},
    )
    sig_ebbinghaus = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_math,
        mark_impact=2.0,
        headline="فراموشی در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور",
        diagnostic_facts={"forgotten_errors": 2},
    )

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_ebbinghaus, sig_speed],
        catalog_names={cat_math: ("ریاضی", None)},
        active_patterns_by_catalog={},
    )

    assert len(curated) == 1
    assert curated[0].pattern_type is domain.PatternType.SPEED_DEFICIT
    assert curated[0].mark_impact == 8.0


def test_curate_primary_bottlenecks_discipline_tie_breakers() -> None:
    cat_math = domain.CatalogId(uuid4())
    cat_bio = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    # Math: Tied at 4 errors each
    math_speed = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=4.0,
        headline="مدیریت زمان در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 4},
    )
    math_ebbinghaus = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_math,
        mark_impact=4.0,
        headline="فراموشی در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور",
        diagnostic_facts={"forgotten_errors": 4},
    )

    # Biology: Tied at 5 errors each
    bio_speed = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_bio,
        mark_impact=5.0,
        headline="مدیریت زمان در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 5},
    )
    bio_ebbinghaus = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        mark_impact=5.0,
        headline="فراموشی در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور",
        diagnostic_facts={"forgotten_errors": 5},
    )

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [math_speed, math_ebbinghaus, bio_speed, bio_ebbinghaus],
        catalog_names={
            cat_math: ("حسابان و ریاضی", None),
            cat_bio: ("زیست‌شناسی", None),
        },
        active_patterns_by_catalog={},
    )

    assert len(curated) == 2
    # Bio has 5 errors, Math has 4 errors -> Bio sorted first
    assert curated[0].catalog_id == cat_bio
    assert curated[0].pattern_type is domain.PatternType.EBBINGHAUS_DECAY  # Descriptive winner

    assert curated[1].catalog_id == cat_math
    assert curated[1].pattern_type is domain.PatternType.SPEED_DEFICIT  # Computational winner


def test_curate_primary_bottlenecks_active_pattern_stickiness() -> None:
    cat_math = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    # Active pattern is SPEED_DEFICIT
    active_patterns = {cat_math: domain.PatternType.SPEED_DEFICIT}

    sig_speed = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=3.0,
        headline="مدیریت زمان در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 3},
    )
    sig_ebbinghaus = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_math,
        mark_impact=7.0,  # Higher error count!
        headline="فراموشی در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور",
        diagnostic_facts={"forgotten_errors": 7},
    )

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_ebbinghaus, sig_speed],
        catalog_names={cat_math: ("ریاضی", None)},
        active_patterns_by_catalog=active_patterns,
    )

    # Stickiness: SPEED_DEFICIT is chosen because it was active and re-triggered,
    # even though EBBINGHAUS_DECAY had 7 errors!
    assert len(curated) == 1
    assert curated[0].pattern_type is domain.PatternType.SPEED_DEFICIT
    assert curated[0].mark_impact == 3.0


def test_curate_primary_bottlenecks_active_pattern_clean_transition() -> None:
    cat_math = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    # Active pattern was SPEED_DEFICIT
    active_patterns = {cat_math: domain.PatternType.SPEED_DEFICIT}

    # In this new exam, SPEED_DEFICIT did not trigger (0 time errors); only EBBINGHAUS_DECAY triggered
    sig_ebbinghaus = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_math,
        mark_impact=4.0,
        headline="فراموشی در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور",
        diagnostic_facts={"forgotten_errors": 4},
    )

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_ebbinghaus],
        catalog_names={cat_math: ("ریاضی", None)},
        active_patterns_by_catalog=active_patterns,
    )

    # Since active pattern didn't trigger, new bottleneck is free to be addressed
    assert len(curated) == 1
    assert curated[0].pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    assert curated[0].mark_impact == 4.0


def test_curate_primary_bottlenecks_sorting_across_catalogs() -> None:
    cat_bio = domain.CatalogId(uuid4())
    cat_math = domain.CatalogId(uuid4())
    cat_phys = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    sig_bio = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        mark_impact=3.0,
        headline="افت ماندگاری در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="افزایش مرور",
        diagnostic_facts={"forgotten_errors": 3},
    )
    sig_math = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=9.0,
        headline="کسری سرعت در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 9},
    )
    sig_phys = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_phys,
        mark_impact=6.0,
        headline="کسری سرعت در فیزیک",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 6},
    )

    # Input order: Bio (3), Phys (6), Math (9)
    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_bio, sig_phys, sig_math],
        catalog_names={
            cat_bio: ("زیست‌شناسی", None),
            cat_phys: ("فیزیک", None),
            cat_math: ("ریاضی", None),
        },
        active_patterns_by_catalog={},
    )

    assert len(curated) == 3
    # Sorted descending by error frequency: Math (9) -> Phys (6) -> Bio (3)
    assert curated[0].catalog_id == cat_math
    assert curated[0].mark_impact == 9.0
    assert curated[1].catalog_id == cat_phys
    assert curated[1].mark_impact == 6.0
    assert curated[2].catalog_id == cat_bio
    assert curated[2].mark_impact == 3.0


def test_calculate_representative_weekly_study_volume() -> None:
    # 1. Balanced study across 2 weeks
    balanced_days: dict[date, int] = {
        date(2026, 10, i): 50 for i in range(1, 15)
    }  # W1: 350 min, W2: 350 min
    vol, var_detected, note = domain.calculate_representative_weekly_study_volume(
        balanced_days
    )
    assert vol == 350
    assert var_detected is False
    assert note is None

    # 2. Empty daily study map with fallback total minutes
    vol_fallback, var_fallback, note_fallback = (
        domain.calculate_representative_weekly_study_volume({}, total_study_minutes=600)
    )
    assert vol_fallback == 300
    assert var_fallback is False
    assert note_fallback is None

    # 3. Asymmetric: Week 1 normal (500 min), Week 2 slump (100 min)
    asymmetric_w2_drop: dict[date, int] = {
        date(2026, 10, 1): 500,
        date(2026, 10, 8): 100,
    }
    vol_w1, var_w1, note_w1 = domain.calculate_representative_weekly_study_volume(
        asymmetric_w2_drop
    )
    assert vol_w1 == 500
    assert var_w1 is True
    assert note_w1 is not None
    assert "هفته دوم" in note_w1

    # 4. Asymmetric: Week 1 slump (80 min), Week 2 normal (450 min)
    asymmetric_w1_drop: dict[date, int] = {
        date(2026, 10, 2): 80,
        date(2026, 10, 10): 450,
    }
    vol_w2, var_w2, note_w2 = domain.calculate_representative_weekly_study_volume(
        asymmetric_w1_drop
    )
    assert vol_w2 == 450
    assert var_w2 is True
    assert note_w2 is not None
    assert "هفته اول" in note_w2


def test_get_subject_konkur_weight() -> None:
    # Grade 12 Experimental track weights
    assert (
        domain.get_subject_konkur_weight("زیست‌شناسی", 12, "experimental_sciences")
        == 12.0
    )
    assert (
        domain.get_subject_konkur_weight("شیمی دوازدهم", 12, "experimental_sciences")
        == 9.0
    )
    assert (
        domain.get_subject_konkur_weight("زمین‌شناسی", 12, "experimental_sciences")
        == 1.0
    )

    # Grade 11 has uniform weight 1.0
    assert (
        domain.get_subject_konkur_weight("زیست‌شناسی", 11, "experimental_sciences")
        == 1.0
    )
    assert (
        domain.get_subject_konkur_weight("زمین‌شناسی", 11, "experimental_sciences")
        == 1.0
    )
