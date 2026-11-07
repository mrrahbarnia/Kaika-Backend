"""Tests for domain rules, directional deltas, two-week variance, and curation policies."""

from datetime import date
from uuid import uuid4

from src.modules.insight import domain

from .support import make_subject_snapshot


def test_directional_deltas_without_previous_exam() -> None:
    current = make_subject_snapshot(wrong_count=4, subject_weight=2.0)
    delta = domain.evaluate_directional_deltas(current, None)

    assert delta.accuracy_delta == 0.0
    assert delta.error_delta == 0
    assert delta.mark_impact == 8.0


def test_directional_deltas_with_previous_exam() -> None:
    current = make_subject_snapshot(
        accuracy_rate=0.80, wrong_count=2, subject_weight=1.5
    )
    previous = make_subject_snapshot(
        accuracy_rate=0.60, wrong_count=6, subject_weight=1.5
    )
    delta = domain.evaluate_directional_deltas(current, previous)

    assert delta.accuracy_delta == 0.20
    assert delta.error_delta == -4
    assert delta.mark_impact == 6.0


def test_curate_top_signals_limits_to_balanced_duo() -> None:
    cat = domain.CatalogId(uuid4())
    chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    signals: list[domain.EvaluatedSignal] = [
        domain.EvaluatedSignal(
            category=domain.InsightCategory.SUPERPOWER,
            pattern_type=domain.PatternType.WINNING_FORMULA,
            catalog_id=cat,
            mark_impact=10.0,
            headline="Win 1",
            chart=chart,
            prescription_type=None,
            action_text="Keep up",
        ),
        domain.EvaluatedSignal(
            category=domain.InsightCategory.SUPERPOWER,
            pattern_type=domain.PatternType.WINNING_FORMULA,
            catalog_id=cat,
            mark_impact=20.0,
            headline="Win 2",
            chart=chart,
            prescription_type=None,
            action_text="Keep up",
        ),
        domain.EvaluatedSignal(
            category=domain.InsightCategory.SUPERPOWER,
            pattern_type=domain.PatternType.WINNING_FORMULA,
            catalog_id=cat,
            mark_impact=5.0,
            headline="Win 3",
            chart=chart,
            prescription_type=None,
            action_text="Keep up",
        ),
        domain.EvaluatedSignal(
            category=domain.InsightCategory.BOTTLENECK,
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=cat,
            mark_impact=30.0,
            headline="Loss 1",
            chart=chart,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            action_text="Practice",
        ),
        domain.EvaluatedSignal(
            category=domain.InsightCategory.BOTTLENECK,
            pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
            catalog_id=cat,
            mark_impact=15.0,
            headline="Loss 2",
            chart=chart,
            prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
            action_text="Review",
        ),
        domain.EvaluatedSignal(
            category=domain.InsightCategory.BOTTLENECK,
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=cat,
            mark_impact=8.0,
            headline="Loss 3",
            chart=chart,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            action_text="Practice",
        ),
    ]

    curated = domain.curate_top_signals(signals, max_superpowers=2, max_bottlenecks=2)

    assert len(curated) == 4
    superpowers = [
        s for s in curated if s.category is domain.InsightCategory.SUPERPOWER
    ]
    bottlenecks = [
        s for s in curated if s.category is domain.InsightCategory.BOTTLENECK
    ]

    assert len(superpowers) == 2
    assert superpowers[0].mark_impact == 20.0
    assert superpowers[1].mark_impact == 10.0

    assert len(bottlenecks) == 2
    assert bottlenecks[0].mark_impact == 30.0
    assert bottlenecks[1].mark_impact == 15.0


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


def test_curate_top_signals_with_konkur_weights() -> None:
    cat_bio = domain.CatalogId(uuid4())
    cat_chem = domain.CatalogId(uuid4())
    cat_geo = domain.CatalogId(uuid4())

    catalog_names = {
        cat_bio: ("زیست‌شناسی", None),
        cat_chem: ("شیمی", None),
        cat_geo: ("زمین‌شناسی", None),
    }

    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON,
        student_value=1.0,
        recommended_value=2.0,
        unit="QUESTIONS",
        labels=("a", "b"),
        data_points=(1.0, 2.0),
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
        target_minutes=90,
    )
    sig_chem = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_chem,
        mark_impact=3.0,
        headline="افت ماندگاری در شیمی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="افزایش مرور",
        target_minutes=90,
    )
    sig_geo = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_geo,
        mark_impact=5.0,  # Highest unweighted question loss!
        headline="افت ماندگاری در زمین",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="افزایش مرور",
        target_minutes=90,
    )

    signals = [sig_geo, sig_bio, sig_chem]

    # For Grade 12 Experimental track:
    # Bio weight = 12 (3 * 12 = 36)
    # Chem weight = 9 (3 * 9 = 27)
    # Geo weight = 1 (5 * 1 = 5)
    # Bio and Chem should be curated as top 2 bottlenecks even though Geo lost 5 questions!
    curated_g12 = domain.curate_top_signals(
        signals,
        max_bottlenecks=2,
        grade_ordinal=12,
        track_code="experimental_sciences",
        catalog_names=catalog_names,
    )
    assert len(curated_g12) == 2
    assert curated_g12[0].catalog_id == cat_bio
    assert curated_g12[1].catalog_id == cat_chem
    # mark_impact remains untouched (raw count) for transparent UI display
    assert curated_g12[0].mark_impact == 3.0
    assert curated_g12[1].mark_impact == 3.0

    # For Grade 11: Uniform weight 1.0 -> Geo (5.0) ranks first
    curated_g11 = domain.curate_top_signals(
        signals,
        max_bottlenecks=2,
        grade_ordinal=11,
        track_code="experimental_sciences",
        catalog_names=catalog_names,
    )
    assert len(curated_g11) == 2
    assert curated_g11[0].catalog_id == cat_geo
    assert curated_g11[0].mark_impact == 5.0
