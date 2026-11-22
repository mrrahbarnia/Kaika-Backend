"""Tests for domain rules, two-week variance, and curation policies."""

from dataclasses import dataclass
from datetime import date
from uuid import UUID, uuid4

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
        unresolved_locks={},
        suppressed_catalogs=set(),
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
        unresolved_locks={},
        suppressed_catalogs=set(),
    )

    assert len(curated) == 2
    # Bio has 5 errors, Math has 4 errors -> Bio sorted first
    assert curated[0].catalog_id == cat_bio
    assert (
        curated[0].pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    )  # Descriptive winner

    assert curated[1].catalog_id == cat_math
    assert (
        curated[1].pattern_type is domain.PatternType.SPEED_DEFICIT
    )  # Computational winner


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
        unresolved_locks={},
        suppressed_catalogs=set(),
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
        unresolved_locks={},
        suppressed_catalogs=set(),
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
        unresolved_locks={},
        suppressed_catalogs=set(),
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


@dataclass(frozen=True)
class DummyExamSubjectInput:
    subject_id: UUID | str
    score_percentage: float
    total_questions: int
    correct_count: int
    wrong_count: int
    unanswered_count: int
    reasons_count: dict[str, int]
    topics: tuple[domain.ExamTopicScoreInput, ...] = ()


def test_evaluate_student_cadence_tri_state_segmentation() -> None:
    # Segment 1: Active with completed exams (>= 1) -> GENERATE_REPORT
    assert (
        domain.evaluate_student_cadence(
            exam_analysis_count=1,
            has_habit_telemetry=True,
        )
        is domain.StudentCadenceAction.GENERATE_REPORT
    )
    assert (
        domain.evaluate_student_cadence(
            exam_analysis_count=2,
            has_habit_telemetry=False,
        )
        is domain.StudentCadenceAction.GENERATE_REPORT
    )

    # Segment 2: Active without exam (0 exams, but has habit telemetry) -> SEND_NUDGE
    assert (
        domain.evaluate_student_cadence(
            exam_analysis_count=0,
            has_habit_telemetry=True,
        )
        is domain.StudentCadenceAction.SEND_NUDGE
    )

    # Segment 3: Inactive (0 exams, no habit telemetry) -> SKIP_INACTIVE
    assert (
        domain.evaluate_student_cadence(
            exam_analysis_count=0,
            has_habit_telemetry=False,
        )
        is domain.StudentCadenceAction.SKIP_INACTIVE
    )


def test_classify_block_telemetry_breakdowns() -> None:
    # 1. Study block
    b_study = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.STUDY,
        question_mode=None,
        duration_minutes=45,
    )
    assert b_study.study_minutes == 45
    assert b_study.review_minutes == 0
    assert b_study.question_blocks_executed_count == 0

    # 2. Review block
    b_rev = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.REVIEW,
        question_mode=None,
        duration_minutes=30,
    )
    assert b_rev.review_minutes == 30
    assert b_rev.study_minutes == 0

    # 3. Video block
    b_vid = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.VIDEO,
        question_mode=None,
        duration_minutes=60,
    )
    assert b_vid.video_minutes == 60

    # 4. Questions with TIMED mode
    b_timed = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.TIMED,
        duration_minutes=40,
    )
    assert b_timed.timed_question_minutes == 40
    assert b_timed.question_blocks_executed_count == 1

    # 5. Questions with PRACTICE mode
    b_practice = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.PRACTICE,
        duration_minutes=50,
    )
    assert b_practice.practice_question_minutes == 50
    assert b_practice.question_blocks_executed_count == 1

    # 6. Questions with EDUCATIONAL mode
    b_edu = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
        duration_minutes=35,
    )
    assert b_edu.educational_question_minutes == 35
    assert b_edu.question_blocks_executed_count == 1

    # 7. Questions with EXAM mode
    b_exam = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.EXAM,
        duration_minutes=80,
    )
    assert b_exam.exam_question_minutes == 80
    assert b_exam.question_blocks_executed_count == 1

    # 8. Questions with REVIEW mode
    b_rev_q = domain.classify_block_telemetry(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.REVIEW,
        duration_minutes=45,
    )
    assert b_rev_q.review_question_minutes == 45
    assert b_rev_q.review_minutes == 0
    assert b_rev_q.question_blocks_executed_count == 1


def test_normalize_exam_subjects_mapping() -> None:
    sub_id = uuid4()
    raw_reasons: dict[str, int] = {
        "poor_time_management": 4,
        "FORGOTTEN": 3,
        "INVALID_UNKNOWN_REASON": 10,
    }
    input_item = DummyExamSubjectInput(
        subject_id=sub_id,
        score_percentage=65.5,
        total_questions=20,
        correct_count=13,
        wrong_count=5,
        unanswered_count=2,
        reasons_count=raw_reasons,
    )

    normalized: list[domain.CompletedExamSubjectDict] = domain.normalize_exam_subjects(
        [input_item]
    )
    assert len(normalized) == 1
    item = normalized[0]
    assert item["subject_id"] == str(sub_id)
    assert item["score_percentage"] == 65.5
    assert item["reasons_count"].get("POOR_TIME_MANAGEMENT") == 4
    assert item["reasons_count"].get("FORGOTTEN") == 3
    assert "INVALID_UNKNOWN_REASON" not in item["reasons_count"]


def test_build_report_sections_and_assemble_structured_report() -> None:
    cat_id = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON,
        student_value=15.0,
        recommended_value=30.0,
        unit="MINUTES",
    )
    sig = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        mark_impact=5.0,
        headline="کسری سرعت",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار اضافه کنید",
        diagnostic_facts={"pace_ratio": 1.4},
        stability=domain.PatternStability.PERSISTENT,
        triggered_exams=("آزمون ۱", "آزمون ۲"),
        clean_exams=(),
        target_minutes=60,
    )

    # 1. Emerging pattern (0 existing occurrences)
    pattern_occ_zero: dict[tuple[domain.PatternType, domain.CatalogId], int] = {
        (domain.PatternType.SPEED_DEFICIT, cat_id): 0
    }
    catalog_names_with_topic: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_id: ("ریاضی", "مشتق")
    }

    sections_emerging = domain.build_report_sections(
        [sig],
        pattern_occurrences=pattern_occ_zero,
        catalog_names=catalog_names_with_topic,
    )
    assert len(sections_emerging) == 1
    sec1 = sections_emerging[0]
    assert sec1.recommendation.confidence_level is domain.ConfidenceLevel.EMERGING
    assert sec1.recommendation.repetition_count == 1
    assert "در درس ریاضی (مبحث مشتق)" in sec1.headline
    assert sec1.recommendation.target_minutes == 60

    # 2. Confirmed pattern (2 existing occurrences)
    pattern_occ_two: dict[tuple[domain.PatternType, domain.CatalogId], int] = {
        (domain.PatternType.SPEED_DEFICIT, cat_id): 2
    }
    catalog_names_subject_only: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_id: ("زیست‌شناسی", None)
    }
    sig_bio = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        mark_impact=3.0,
        headline="کسری سرعت",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار",
        diagnostic_facts={},
        target_minutes=45,
    )
    sections_confirmed = domain.build_report_sections(
        [sig_bio],
        pattern_occurrences=pattern_occ_two,
        catalog_names=catalog_names_subject_only,
    )
    assert len(sections_confirmed) == 1
    sec2 = sections_confirmed[0]
    assert sec2.recommendation.confidence_level is domain.ConfidenceLevel.CONFIRMED
    assert sec2.recommendation.repetition_count == 3
    assert "در درس زیست‌شناسی" in sec2.headline
    assert "(مبحث" not in sec2.headline

    # 3. Assemble structured report
    section_narratives: dict[str, str] = {
        sec1.section_id: "روایت تحلیل مبحث مشتق برای دانش‌آموز."
    }
    assembled = domain.assemble_structured_report(
        sections=[sec1],
        general_narrative="روایت کلی عملکرد دوهفته‌ای",
        section_narratives=section_narratives,
        has_habit_telemetry=True,
    )
    assert assembled.general_narrative == "روایت کلی عملکرد دوهفته‌ای"
    assert assembled.summary.total_bottlenecks == 1
    assert assembled.summary.total_superpowers == 0
    assert assembled.summary.has_habit_telemetry is True
    assert len(assembled.sections) == 1
    assert assembled.sections[0].narrative == "روایت تحلیل مبحث مشتق برای دانش‌آموز."


def test_adapt_prescription_speed_deficit_timed_to_foundation_pivot() -> None:
    cat_math = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=5.0,
        headline="کسری سرعت در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار",
        target_minutes=60,
    )
    # Student COMPLIED with ADD_TIMED_TESTS, but outcome was UNRESOLVED
    follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_minutes=60,
        completed_minutes=60,
        compliance_status=domain.ComplianceStatus.COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    # Computational subject (ریاضی) -> pivots to foundational practice focusing on mental math & archetypes
    adapted_math = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="ریاضی ۳",
    )
    assert (
        adapted_math.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted_math.target_minutes == 60
    assert adapted_math.adaptation_reason == "PIVOT_TIMED_TO_FOUNDATION"
    assert "تمرین آموزشی بدون زمان" in adapted_math.action_text
    assert "روان‌سازی محاسبات" in adapted_math.action_text

    # Descriptive subject (زیست) -> pivots to foundational practice focusing on option elimination & traps
    adapted_bio = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="زیست‌شناسی",
    )
    assert (
        adapted_bio.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted_bio.adaptation_reason == "PIVOT_TIMED_TO_FOUNDATION"
    assert "شناسایی دام‌ها" in adapted_bio.action_text


def test_adapt_prescription_speed_deficit_maintain_foundation_deepen_focus() -> None:
    cat_math = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=5.0,
        headline="کسری سرعت در ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        action_text="تمرین پایه‌ای",
        target_minutes=75,
    )
    # Student PARTIALLY_COMPLIED with STRENGTHEN_FOUNDATIONAL_PRACTICE, outcome UNRESOLVED
    follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        target_minutes=75,
        completed_minutes=50,
        compliance_status=domain.ComplianceStatus.PARTIALLY_COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    adapted = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="حسابان ۲",
    )
    assert (
        adapted.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted.target_minutes == 75
    assert adapted.adaptation_reason == "MAINTAIN_FOUNDATION_DEEPEN_FOCUS"
    assert "استمرار تمرین مفهومی" in adapted.action_text


def test_adapt_prescription_ebbinghaus_dosage_to_pre_exam_question_review() -> None:
    cat_bio = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        mark_impact=4.0,
        headline="فراموشی در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="افزایش مرور",
        target_minutes=90,
    )
    follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        target_minutes=90,
        completed_minutes=90,
        compliance_status=domain.ComplianceStatus.COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    adapted = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="زیست‌شناسی",
    )
    assert (
        adapted.prescription_type
        is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    )
    assert adapted.target_minutes == 90
    assert (
        adapted.adaptation_reason == "PIVOT_DOSAGE_TO_PRE_EXAM_QUESTION_REVIEW"
    )
    assert "لنگر انداختن واحدهای مرور" in adapted.action_text
    assert "تست‌های نشان‌دار" in adapted.action_text


def test_adapt_prescription_ebbinghaus_active_question_review_pivot() -> None:
    cat_chem = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_chem,
        mark_impact=4.0,
        headline="فراموشی در شیمی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        action_text="لنگر مرور",
        target_minutes=60,
    )
    follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_minutes=60,
        completed_minutes=60,
        compliance_status=domain.ComplianceStatus.COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    adapted = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="شیمی ۳",
    )
    assert (
        adapted.prescription_type
        is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    )
    assert (
        adapted.adaptation_reason == "PIVOT_PASSIVE_TO_ACTIVE_QUESTION_REVIEW"
    )
    assert "تبدیل مرور به حل فعال تست" in adapted.action_text


def test_adapt_prescription_micro_dosing_when_ignored() -> None:
    cat_phys = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_phys,
        mark_impact=6.0,
        headline="کسری سرعت فیزیک",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار",
        target_minutes=60,
    )
    # Student IGNORED the prescription (0 mins completed)
    follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_minutes=60,
        completed_minutes=0,
        compliance_status=domain.ComplianceStatus.IGNORED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    adapted = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="فیزیک",
    )
    assert adapted.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    # Cut in half: 60 // 2 = 30
    assert adapted.target_minutes == 30
    assert adapted.adaptation_reason == "MICRO_DOSING_RESTART"
    assert "شروع دوباره با گام‌های سبک و بدون فشار" in adapted.action_text
    assert "30 دقیقه در دو هفته" in adapted.action_text


def test_intra_period_trajectory_improving_consolidation_and_chronological_sort() -> None:
    cat_bio = domain.CatalogId(uuid4())
    # Pass exams deliberately OUT OF ORDER (Exam 2 clean on Oct 13 BEFORE Exam 1 triggered on Oct 6)
    snap_later_clean = domain.ExamSubjectSnapshot(
        catalog_id=cat_bio,
        total_questions=20,
        correct_count=16,
        wrong_count=4,
        unanswered_count=0,
        accuracy_rate=0.80,
        reasons_count={"FORGOTTEN": 0},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون دوم (پاک)",
        exam_date=date(2026, 10, 13),
    )
    snap_earlier_triggered = domain.ExamSubjectSnapshot(
        catalog_id=cat_bio,
        total_questions=20,
        correct_count=12,
        wrong_count=6,
        unanswered_count=2,
        accuracy_rate=0.60,
        reasons_count={"FORGOTTEN": 5},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون اول (خطا)",
        exam_date=date(2026, 10, 6),
    )
    # Weekly study volume = 330m -> 18% = 59.4 -> 60m weekly -> 120m 2-week target.
    # Because trajectory is IMPROVING (clean on final exam), consolidation cuts 120m -> 60m!
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=cat_bio,
        planned_minutes=660,
        actual_minutes=660,
        study_minutes=660,
        review_minutes=0,
        video_minutes=0,
        timed_question_minutes=0,
        practice_question_minutes=0,
        daily_study_minutes={
            date(2026, 10, 2): 330,
            date(2026, 10, 10): 330,
        },
        daily_review_minutes={},
    )

    signals = domain.evaluate_signals(
        habits=[habit],
        snapshots={cat_bio: [snap_later_clean, snap_earlier_triggered]},
        habit_summaries={},
        catalog_names={cat_bio: ("زیست‌شناسی", None)},
        pending_prescriptions_by_catalog={},
    )
    ebb = next(
        s for s in signals if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    )
    assert ebb.stability is domain.PatternStability.FLUCTUATING
    assert ebb.diagnostic_facts.get("intra_period_trend") == (
        domain.IntraPeriodTrend.IMPROVING.value
    )
    assert ebb.triggered_exams == ("آزمون اول (خطا)",)
    assert ebb.clean_exams == ("آزمون دوم (پاک)",)
    assert ebb.target_minutes == 60
    assert ebb.diagnostic_facts.get("prescribed_target_minutes") == 60
    assert "تثبیت روند رو به بهبود اخیر" in ebb.action_text
    assert "در مجموع 60 دقیقه" in ebb.action_text


def test_intra_period_trajectory_regressing_and_volatile() -> None:
    cat_math = domain.CatalogId(uuid4())
    habit = domain.HabitTelemetrySnapshot(
        catalog_id=cat_math,
        planned_minutes=660,
        actual_minutes=660,
        study_minutes=660,
        review_minutes=0,
        video_minutes=0,
        timed_question_minutes=0,
        practice_question_minutes=0,
        daily_study_minutes={
            date(2026, 10, 2): 330,
            date(2026, 10, 10): 330,
        },
    )

    # 1. REGRESSING: Exam 1 clean (Oct 6) -> Exam 2 triggered (Oct 13)
    snap_e1_clean = domain.ExamSubjectSnapshot(
        catalog_id=cat_math,
        total_questions=20,
        correct_count=16,
        wrong_count=4,
        unanswered_count=0,
        accuracy_rate=0.80,
        reasons_count={"POOR_TIME_MANAGEMENT": 0},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون ۱",
        exam_date=date(2026, 10, 6),
    )
    snap_e2_triggered = domain.ExamSubjectSnapshot(
        catalog_id=cat_math,
        total_questions=20,
        correct_count=12,
        wrong_count=6,
        unanswered_count=2,
        accuracy_rate=0.60,
        reasons_count={"POOR_TIME_MANAGEMENT": 4},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون ۲",
        exam_date=date(2026, 10, 13),
    )

    reg_signals = domain.evaluate_signals(
        habits=[habit],
        snapshots={cat_math: [snap_e1_clean, snap_e2_triggered]},
        habit_summaries={},
        catalog_names={cat_math: ("ریاضی", None)},
        pending_prescriptions_by_catalog={},
    )
    reg_sig = next(
        s for s in reg_signals if s.pattern_type is domain.PatternType.SPEED_DEFICIT
    )
    assert reg_sig.stability is domain.PatternStability.FLUCTUATING
    assert reg_sig.diagnostic_facts.get("intra_period_trend") == (
        domain.IntraPeriodTrend.REGRESSING.value
    )
    # Full dosage retained (20% of 330m = 66 -> 60m)
    assert reg_sig.target_minutes == 60
    assert reg_sig.mark_impact == 4.0

    # 2. VOLATILE: Exam 1 triggered (6 errors) -> Exam 2 clean -> Exam 3 triggered (3 errors)
    # Latest triggered exam (Exam 3, 3 errors) must be selected as representative evidence
    snap_v1 = domain.ExamSubjectSnapshot(
        catalog_id=cat_math,
        total_questions=20,
        correct_count=10,
        wrong_count=8,
        unanswered_count=2,
        accuracy_rate=0.50,
        reasons_count={"POOR_TIME_MANAGEMENT": 6},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون ۱",
        exam_date=date(2026, 10, 3),
    )
    snap_v2 = domain.ExamSubjectSnapshot(
        catalog_id=cat_math,
        total_questions=20,
        correct_count=16,
        wrong_count=4,
        unanswered_count=0,
        accuracy_rate=0.80,
        reasons_count={"POOR_TIME_MANAGEMENT": 0},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون ۲",
        exam_date=date(2026, 10, 8),
    )
    snap_v3 = domain.ExamSubjectSnapshot(
        catalog_id=cat_math,
        total_questions=20,
        correct_count=14,
        wrong_count=5,
        unanswered_count=1,
        accuracy_rate=0.70,
        reasons_count={"POOR_TIME_MANAGEMENT": 3},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون ۳",
        exam_date=date(2026, 10, 13),
    )
    vol_signals = domain.evaluate_signals(
        habits=[habit],
        snapshots={cat_math: [snap_v1, snap_v2, snap_v3]},
        habit_summaries={},
        catalog_names={cat_math: ("ریاضی", None)},
        pending_prescriptions_by_catalog={},
    )
    vol_sig = next(
        s for s in vol_signals if s.pattern_type is domain.PatternType.SPEED_DEFICIT
    )
    assert vol_sig.stability is domain.PatternStability.FLUCTUATING
    assert vol_sig.diagnostic_facts.get("intra_period_trend") == (
        domain.IntraPeriodTrend.VOLATILE.value
    )
    assert vol_sig.mark_impact == 3.0
    assert vol_sig.target_minutes == 60


def test_curate_primary_bottlenecks_regressing_beats_improving() -> None:
    cat_bio = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    # Ebbinghaus had 5/30 (16.7%) in Exam 1, but finished CLEAN in Exam 2 (IMPROVING)
    sig_ebb_improving = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        mark_impact=5.0,
        headline="فراموشی در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="تثبیت مرور",
        diagnostic_facts={
            "forgotten_errors": 5,
            "intra_period_trend": domain.IntraPeriodTrend.IMPROVING.value,
        },
        error_rate=5 / 30,
        total_questions=30,
        stability=domain.PatternStability.FLUCTUATING,
    )
    # Speed Deficit was clean in Exam 1, then failed with 4/30 (13.3%) in Exam 2 (REGRESSING)
    sig_speed_regressing = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_bio,
        mark_impact=4.0,
        headline="کسری سرعت در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار",
        diagnostic_facts={
            "time_management_errors": 4,
            "intra_period_trend": domain.IntraPeriodTrend.REGRESSING.value,
        },
        error_rate=4 / 30,
        total_questions=30,
        stability=domain.PatternStability.FLUCTUATING,
    )

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_ebb_improving, sig_speed_regressing],
        catalog_names={cat_bio: ("زیست‌شناسی", None)},
        active_patterns_by_catalog={},
        unresolved_locks={},
        suppressed_catalogs=set(),
    )

    assert len(curated) == 1
    assert curated[0].pattern_type is domain.PatternType.SPEED_DEFICIT
    assert curated[0].diagnostic_facts.get("intra_period_trend") == (
        domain.IntraPeriodTrend.REGRESSING.value
    )
