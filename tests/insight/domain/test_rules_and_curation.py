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
class DummyExamSectionInput:
    section_id: UUID | str
    wrong_count: int
    unanswered_count: int
    uncertain_correct_count: int
    reasons_count: dict[str, int]
    solution_understanding_counts: dict[str, int]


@dataclass(frozen=True)
class DummyExamSubjectInput:
    subject_id: UUID | str
    score_percentage: float
    total_questions: int
    correct_count: int
    wrong_count: int
    unanswered_count: int
    reasons_count: dict[str, int]
    tested_section_ids: tuple[UUID | str, ...] = ()
    sections: tuple[domain.ExamSectionScoreInput, ...] = ()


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
    sec_1 = uuid4()
    sec_2 = uuid4()
    raw_reasons: dict[str, int] = {
        "poor_time_management": 4,
        "FORGOTTEN": 3,
        "INVALID_UNKNOWN_REASON": 10,
    }
    sec_reasons: dict[str, int] = {"POOR_TIME_MANAGEMENT": 2}
    sec_understanding: dict[str, int] = {
        "still_not_understood": 1,
        "SELF_UNDERSTOOD": 1,
    }
    input_item = DummyExamSubjectInput(
        subject_id=sub_id,
        score_percentage=65.5,
        total_questions=20,
        correct_count=13,
        wrong_count=5,
        unanswered_count=2,
        reasons_count=raw_reasons,
        tested_section_ids=(sec_1, sec_2),
        sections=(
            DummyExamSectionInput(
                section_id=sec_1,
                wrong_count=2,
                unanswered_count=0,
                uncertain_correct_count=0,
                reasons_count=sec_reasons,
                solution_understanding_counts=sec_understanding,
            ),
        ),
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
    assert item["tested_section_ids"] == [str(sec_1), str(sec_2)]
    assert len(item["sections"]) == 1
    assert item["sections"][0]["solution_understanding_counts"] == {
        "STILL_NOT_UNDERSTOOD": 1,
        "SELF_UNDERSTOOD": 1,
    }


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
    assert (
        adapted_math.headline
        == "تغییر استراتژی به تقویت تسلط مفهومی و حل تست بدون زمان"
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
    assert (
        adapted_bio.headline == "تغییر استراتژی به تقویت تسلط مفهومی و حل تست بدون زمان"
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
    assert adapted.headline == "استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی"
    assert adapted.target_minutes == 75
    assert adapted.adaptation_reason == "MAINTAIN_FOUNDATION_DEEPEN_FOCUS"
    assert "استمرار تمرین مفهومی" in adapted.action_text
    assert domain.format_prescription_target_text(75) in adapted.action_text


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

    # Memorizing discipline -> quick key-point recall + marked tests in 48h window
    adapted_bio = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="زیست‌شناسی",
    )
    assert (
        adapted_bio.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    )
    assert (
        adapted_bio.headline
        == "تغییر استراتژی مرور و لنگر انداختن آن به ۴۸ ساعت پیش از آزمون"
    )
    assert adapted_bio.target_minutes == 90
    assert adapted_bio.adaptation_reason == "PIVOT_DOSAGE_TO_PRE_EXAM_QUESTION_REVIEW"
    assert (
        "لنگر انداختن واحدهای مرور به بازه ۴۸ ساعت پیش از آزمون"
        in adapted_bio.action_text
    )
    assert "بازیابی سریع نکات کلیدی" in adapted_bio.action_text
    assert "تست‌های نشان‌دار" in adapted_bio.action_text
    assert domain.format_prescription_target_text(90) in adapted_bio.action_text

    # Computational discipline -> formula recall + re-solving marked questions in 48h window
    adapted_phys = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="فیزیک ۳",
    )
    assert (
        adapted_phys.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    )
    assert "بازخوانی فرمول‌ها و حل مجدد تست‌های نشان‌دار" in adapted_phys.action_text
    assert domain.format_prescription_target_text(90) in adapted_phys.action_text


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

    # Memorizing discipline -> active recall from textbook reading within 48h pre-exam window
    adapted_chem = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="شیمی ۳",
    )
    assert (
        adapted_chem.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    )
    assert (
        adapted_chem.headline
        == "تغییر روش مرور ۴۸ ساعت پیش از آزمون به بازیابی فعال با حل تست"
    )
    assert adapted_chem.adaptation_reason == "PIVOT_PASSIVE_TO_ACTIVE_QUESTION_REVIEW"
    assert "۴۸ ساعت پیش از آزمون" in adapted_chem.action_text
    assert "روخوانی متن به بازیابی فعال" in adapted_chem.action_text
    assert domain.format_prescription_target_text(60) in adapted_chem.action_text

    # Computational discipline -> independent solving of marked questions instead of reading solutions
    adapted_math = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=follow_up,
        subject_name="ریاضی ۳",
    )
    assert (
        adapted_math.headline
        == "تغییر روش مرور ۴۸ ساعت پیش از آزمون به بازیابی فعال با حل تست"
    )
    assert "روخوانی جزوه و پاسخ‌نامه" in adapted_math.action_text
    assert "حل مستقل تست‌های نشان‌دار" in adapted_math.action_text
    assert domain.format_prescription_target_text(60) in adapted_math.action_text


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
    assert adapted.headline == candidate.headline
    # Cut in half: 60 // 2 = 30
    assert adapted.target_minutes == 30
    assert adapted.adaptation_reason == "MICRO_DOSING_RESTART"
    assert "شروع دوباره با گام‌های سبک و بدون فشار" in adapted.action_text
    assert domain.format_prescription_target_text(30) in adapted.action_text
    assert "۱۰ دقیقه" not in adapted.action_text
    assert "در روز" not in adapted.action_text

    # Ebbinghaus ANCHOR_PRE_EXAM_REVIEW ignored -> preserves 48h pre-exam window & scaled dosage
    anchor_candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_phys,
        mark_impact=4.0,
        headline="فاصله زمانی زیاد آخرین مرور تا روز آزمون و محو الگوها",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        action_text="انتقال واحدهای مطالعاتی مرور به ۴۸ ساعت پیش از آزمون",
        target_minutes=60,
    )
    anchor_follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_minutes=60,
        completed_minutes=0,
        compliance_status=domain.ComplianceStatus.IGNORED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )
    adapted_anchor_phys = domain.adapt_prescription_from_clinical_history(
        candidate=anchor_candidate,
        follow_up=anchor_follow_up,
        subject_name="فیزیک",
    )
    assert (
        adapted_anchor_phys.prescription_type
        is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
    )
    assert adapted_anchor_phys.target_minutes == 30
    assert adapted_anchor_phys.headline == anchor_candidate.headline
    assert adapted_anchor_phys.adaptation_reason == "MICRO_DOSING_RESTART"
    assert "۴۸ ساعت پیش از آزمون" in adapted_anchor_phys.action_text
    assert "مرور فرمول‌ها و چند تست نشان‌دار" in adapted_anchor_phys.action_text
    assert domain.format_prescription_target_text(30) in adapted_anchor_phys.action_text
    assert "۱۰ دقیقه" not in adapted_anchor_phys.action_text

    # Memorizing ANCHOR_PRE_EXAM_REVIEW ignored -> low-friction key-notes/summaries in 48h window
    adapted_anchor_bio = domain.adapt_prescription_from_clinical_history(
        candidate=anchor_candidate,
        follow_up=anchor_follow_up,
        subject_name="زیست‌شناسی",
    )
    assert "مرور نکات کلیدی و خلاصه‌ها" in adapted_anchor_bio.action_text
    assert "۴۸ ساعت پیش از آزمون" in adapted_anchor_bio.action_text
    assert domain.format_prescription_target_text(30) in adapted_anchor_bio.action_text

    # Ebbinghaus INCREASE_REVIEW_DOSAGE ignored -> discipline-tailored low-friction restart
    dosage_candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_phys,
        mark_impact=4.0,
        headline="افت ماندگاری مطالب به دلیل مرور ناکافی پیش از آزمون",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="افزایش واحدهای مرور",
        target_minutes=60,
    )
    dosage_follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        target_minutes=60,
        completed_minutes=0,
        compliance_status=domain.ComplianceStatus.IGNORED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )
    adapted_dosage_math = domain.adapt_prescription_from_clinical_history(
        candidate=dosage_candidate,
        follow_up=dosage_follow_up,
        subject_name="ریاضی",
    )
    assert "مرور سبک با حل چند تست نشان‌دار" in adapted_dosage_math.action_text
    assert domain.format_prescription_target_text(30) in adapted_dosage_math.action_text

    adapted_dosage_bio = domain.adapt_prescription_from_clinical_history(
        candidate=dosage_candidate,
        follow_up=dosage_follow_up,
        subject_name="زیست‌شناسی",
    )
    assert "مرور سبک نکات کلیدی و مطالب علامت‌دار" in adapted_dosage_bio.action_text
    assert domain.format_prescription_target_text(30) in adapted_dosage_bio.action_text


def test_adapt_prescription_pending_unresolved_compliance_resolution() -> None:
    cat_math = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    candidate = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=5.0,
        headline="بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار",
        target_minutes=60,
    )

    # 1. Still-PENDING with 0 minutes logged + UNRESOLVED -> resolves to IGNORED -> MICRO_DOSING_RESTART
    pending_zero = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_minutes=60,
        completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )
    adapted_zero = domain.adapt_prescription_from_clinical_history(
        candidate=candidate,
        follow_up=pending_zero,
        subject_name="ریاضی",
    )
    assert adapted_zero.adaptation_reason == "MICRO_DOSING_RESTART"
    assert adapted_zero.target_minutes == 30
    assert adapted_zero.headline == candidate.headline

    # 2. Still-PENDING with partial minutes logged (30/60) + UNRESOLVED -> resolves to PARTIALLY_COMPLIED -> pivot
    pending_partial = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_minutes=60,
        completed_minutes=30,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )
    curated = domain.curate_primary_bottlenecks_per_catalog(
        [candidate],
        catalog_names={cat_math: ("ریاضی", None)},
        active_patterns_by_catalog={},
        unresolved_locks={
            cat_math: (domain.PatternType.SPEED_DEFICIT, pending_partial)
        },
        suppressed_catalogs=set(),
    )
    assert len(curated) == 1
    assert (
        curated[0].prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert (
        curated[0].headline == "تغییر استراتژی به تقویت تسلط مفهومی و حل تست بدون زمان"
    )
    assert (
        curated[0].diagnostic_facts["adaptation_reason"] == "PIVOT_TIMED_TO_FOUNDATION"
    )
    assert (
        curated[0].diagnostic_facts["prior_compliance_status"]
        == domain.ComplianceStatus.PARTIALLY_COMPLIED.value
    )


def test_adapt_prescription_speed_deficit_graduate_foundation_to_tier_2_and_tier_1() -> (
    None
):
    cat_bio = domain.CatalogId(uuid4())
    exam_snap = domain.ExamSubjectSnapshot(
        catalog_id=cat_bio,
        total_questions=30,
        correct_count=18,
        wrong_count=8,
        unanswered_count=4,
        accuracy_rate=0.60,
        reasons_count={"POOR_TIME_MANAGEMENT": 5},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون جامع",
        exam_date=date(2026, 10, 14),
    )

    # Prior cycle: student complied with STRENGTHEN_FOUNDATIONAL_PRACTICE,
    # exam time-management errors remained UNRESOLVED, yet home telemetry improved!
    follow_up_complied = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        target_minutes=90,
        completed_minutes=90,
        compliance_status=domain.ComplianceStatus.COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    # 1. Graduated to Tier 2 (Biology 60s standard, student at 90s/q -> pace_ratio = 1.50, acc = 70%)
    tier2_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=cat_bio,
        total_executed_blocks=3,
        reported_blocks_count=3,
        educational_attempted=10,
        educational_correct=8,
        relevant_attempted=20,
        relevant_correct=13,
        relevant_seconds=1800,
        total_attempted=30,
        total_correct=21,
    )
    tier2_sig = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=tier2_summary,
        subject_name="زیست‌شناسی",
        subject_weekly_minutes=200,
    )
    assert tier2_sig is not None
    assert tier2_sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert tier2_sig.diagnostic_facts.get("pace_ratio") == 1.5
    assert tier2_sig.diagnostic_facts.get("total_attempted_questions") == 30

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_bio: ("زیست‌شناسی", None)
    }
    unresolved_locks: dict[
        domain.CatalogId, tuple[domain.PatternType, domain.ClinicalFollowUpData]
    ] = {cat_bio: (domain.PatternType.SPEED_DEFICIT, follow_up_complied)}
    curated = domain.curate_primary_bottlenecks_per_catalog(
        [tier2_sig],
        catalog_names=catalog_names,
        active_patterns_by_catalog={},
        unresolved_locks=unresolved_locks,
        suppressed_catalogs=set(),
    )
    assert len(curated) == 1
    assert curated[0].prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert curated[0].headline == "عبور از مرحله پایه‌ای و ورود به بهبود سرعت تست‌زنی"
    assert (
        curated[0].diagnostic_facts.get("adaptation_reason")
        == "GRADUATE_FOUNDATION_TO_TIMED"
    )
    # Preserves Tier 2 stepped target & cross-and-minus action text and dosage
    assert "75 ثانیه" in curated[0].action_text
    assert "ضربدر و منها" in curated[0].action_text
    assert curated[0].target_minutes == tier2_sig.target_minutes

    # 2. Graduated to Tier 1 / Difficulty Gap (fast at home 50s/q on 60s Bio -> pace_ratio = 0.83)
    diff_gap_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=cat_bio,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=24,
        relevant_correct=18,
        relevant_seconds=1200,
        total_attempted=24,
        total_correct=18,
    )
    diff_gap_sig = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=diff_gap_summary,
        subject_name="زیست‌شناسی",
        subject_weekly_minutes=200,
    )
    assert diff_gap_sig is not None
    adapted_dg = domain.adapt_prescription_from_clinical_history(
        candidate=diff_gap_sig,
        follow_up=follow_up_complied,
        subject_name="زیست‌شناسی",
    )
    assert adapted_dg.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert adapted_dg.adaptation_reason == "GRADUATE_FOUNDATION_TO_TIMED"
    assert adapted_dg.headline == "عبور از مرحله پایه‌ای و ورود به بهبود سرعت تست‌زنی"
    assert "سطح آزمون و چالشی" in adapted_dg.action_text


def test_adapt_prescription_speed_deficit_educational_only_graduation_vs_unverified_fallback() -> (
    None
):
    cat_math = domain.CatalogId(uuid4())
    exam_snap = domain.ExamSubjectSnapshot(
        catalog_id=cat_math,
        total_questions=25,
        correct_count=14,
        wrong_count=7,
        unanswered_count=4,
        accuracy_rate=0.56,
        reasons_count={"POOR_TIME_MANAGEMENT": 4},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون جامع",
        exam_date=date(2026, 10, 14),
    )
    follow_up_partial = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        target_minutes=90,
        completed_minutes=70,
        compliance_status=domain.ComplianceStatus.PARTIALLY_COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )

    # 1. Verified educational-only graduation:
    # Student followed untimed advice strictly (25 EDUCATIONAL questions, 18 correct = 72% >= 50%, 0 timed).
    # evaluate_speed_deficit emits Fallback ADD_TIMED_TESTS with total_attempted_questions=25 (no pace_ratio).
    edu_verified_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=cat_math,
        total_executed_blocks=3,
        reported_blocks_count=3,
        educational_attempted=25,
        educational_correct=18,
        relevant_attempted=0,
        relevant_correct=0,
        relevant_seconds=0,
        total_attempted=25,
        total_correct=18,
    )
    edu_sig = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=edu_verified_summary,
        subject_name="ریاضی",
        subject_weekly_minutes=200,
    )
    assert edu_sig is not None
    assert edu_sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert edu_sig.diagnostic_facts.get("pace_ratio") is None
    assert edu_sig.diagnostic_facts.get("total_attempted_questions") == 25

    adapted_edu = domain.adapt_prescription_from_clinical_history(
        candidate=edu_sig,
        follow_up=follow_up_partial,
        subject_name="ریاضی",
    )
    assert adapted_edu.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert adapted_edu.adaptation_reason == "GRADUATE_FOUNDATION_TO_TIMED"
    assert adapted_edu.headline == "عبور از مرحله پایه‌ای و ورود به بهبود سرعت تست‌زنی"

    # 2. Unverified blind fallback (< 20 reported questions, 2 blocks left unreported):
    # Cannot verify >= 50% accuracy -> MUST stay in MAINTAIN_FOUNDATION_DEEPEN_FOCUS.
    unverified_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=cat_math,
        total_executed_blocks=3,
        reported_blocks_count=1,
        educational_attempted=12,
        educational_correct=8,
        relevant_attempted=0,
        relevant_correct=0,
        relevant_seconds=0,
        total_attempted=12,
        total_correct=8,
    )
    unverified_sig = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=unverified_summary,
        subject_name="ریاضی",
        subject_weekly_minutes=200,
    )
    assert unverified_sig is not None
    assert unverified_sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert unverified_sig.diagnostic_facts.get("total_attempted_questions") == 12

    adapted_unverified = domain.adapt_prescription_from_clinical_history(
        candidate=unverified_sig,
        follow_up=follow_up_partial,
        subject_name="ریاضی",
    )
    assert (
        adapted_unverified.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted_unverified.adaptation_reason == "MAINTAIN_FOUNDATION_DEEPEN_FOCUS"
    assert (
        adapted_unverified.headline
        == "استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی"
    )
    assert "روان‌سازی محاسبات ذهنی" in adapted_unverified.action_text

    # 3. Zero telemetry fallback (habit_summary=None) -> also stays in MAINTAIN_FOUNDATION_DEEPEN_FOCUS
    no_telemetry_sig = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=None,
        subject_name="زیست‌شناسی",
        subject_weekly_minutes=200,
    )
    assert no_telemetry_sig is not None
    adapted_no_tel = domain.adapt_prescription_from_clinical_history(
        candidate=no_telemetry_sig,
        follow_up=follow_up_partial,
        subject_name="زیست‌شناسی",
    )
    assert (
        adapted_no_tel.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted_no_tel.adaptation_reason == "MAINTAIN_FOUNDATION_DEEPEN_FOCUS"
    assert "تقویت تکنیک رد گزینه" in adapted_no_tel.action_text


def test_adapt_prescription_speed_deficit_tier_3_holds_foundation_and_micro_dosing_guard() -> (
    None
):
    cat_bio = domain.CatalogId(uuid4())
    exam_snap = domain.ExamSubjectSnapshot(
        catalog_id=cat_bio,
        total_questions=25,
        correct_count=12,
        wrong_count=8,
        unanswered_count=5,
        accuracy_rate=0.48,
        reasons_count={"POOR_TIME_MANAGEMENT": 5},
        exam_analysis_id=domain.ExamAnalysisId(uuid4()),
        exam_title="آزمون جامع",
        exam_date=date(2026, 10, 14),
    )

    # 1. Still in Tier 3 (> 1.7x pace despite >= 50% accuracy) -> holds MAINTAIN_FOUNDATION_DEEPEN_FOCUS
    tier3_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=cat_bio,
        total_executed_blocks=3,
        reported_blocks_count=3,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=14,
        relevant_seconds=2400,  # 120s/q on 60s Bio -> 2.0x Tier 3
        total_attempted=20,
        total_correct=14,
    )
    tier3_sig = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=tier3_summary,
        subject_name="زیست‌شناسی",
        subject_weekly_minutes=200,
    )
    assert tier3_sig is not None
    assert (
        tier3_sig.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    follow_up_complied = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        target_minutes=90,
        completed_minutes=90,
        compliance_status=domain.ComplianceStatus.COMPLIED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )
    adapted_t3 = domain.adapt_prescription_from_clinical_history(
        candidate=tier3_sig,
        follow_up=follow_up_complied,
        subject_name="زیست‌شناسی",
    )
    assert (
        adapted_t3.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted_t3.adaptation_reason == "MAINTAIN_FOUNDATION_DEEPEN_FOCUS"
    assert adapted_t3.headline == "استمرار نیاز به تقویت یادگیری مفهومی و حل تست آموزشی"

    # 2. Micro-dosing safety guard: Prior was ADD_TIMED_TESTS (IGNORED + UNRESOLVED),
    # but Cycle 2 telemetry triggered the Foundational Mastery Gate (< 50% accuracy).
    # Must micro-dose STRENGTHEN_FOUNDATIONAL_PRACTICE instead of forcing timed tests.
    low_acc_summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=cat_bio,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=10,
        educational_correct=3,
        relevant_attempted=15,
        relevant_correct=6,
        relevant_seconds=1200,
        total_attempted=25,
        total_correct=9,  # 36% < 50%
    )
    foundational_candidate = domain.evaluate_speed_deficit(
        exam_snap,
        habit_summary=low_acc_summary,
        subject_name="زیست‌شناسی",
        subject_weekly_minutes=250,
    )
    assert foundational_candidate is not None
    assert (
        foundational_candidate.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    follow_up_ignored = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_minutes=60,
        completed_minutes=0,
        compliance_status=domain.ComplianceStatus.IGNORED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
    )
    adapted_safe = domain.adapt_prescription_from_clinical_history(
        candidate=foundational_candidate,
        follow_up=follow_up_ignored,
        subject_name="زیست‌شناسی",
    )
    assert (
        adapted_safe.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert adapted_safe.target_minutes == round(
        foundational_candidate.target_minutes * 0.5
    )
    assert adapted_safe.headline == foundational_candidate.headline
    assert adapted_safe.adaptation_reason == "MICRO_DOSING_RESTART"
    assert "تست آموزشی" in adapted_safe.action_text


def test_intra_period_trajectory_improving_consolidation_and_chronological_sort() -> (
    None
):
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
