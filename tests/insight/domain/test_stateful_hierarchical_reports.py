"""Tests for stateful closed-loop intelligence and hierarchical subject reporting."""

from datetime import UTC, date, datetime
from uuid import uuid4

from src.modules.insight import domain

NOW = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
EXAM_DATE_1 = date(2026, 11, 5)
EXAM_DATE_2 = date(2026, 11, 12)


def test_calculate_period_subject_scores_single_and_multi_exam() -> None:
    cat_math = domain.CatalogId(uuid4())
    cat_phys = domain.CatalogId(uuid4())

    exam_records: list[
        tuple[
            str,
            domain.ExamAnalysisId,
            list[domain.CompletedExamSubjectDict],
            date,
        ]
    ] = [
        (
            "Exam 1",
            domain.ExamAnalysisId(uuid4()),
            [
                {
                    "subject_id": str(cat_math),
                    "score_percentage": 90.0,
                    "total_questions": 20,
                    "correct_count": 18,
                    "wrong_count": 2,
                    "unanswered_count": 0,
                    "reasons_count": {},
                    "tested_section_ids": [],
                    "sections": [],
                },
                {
                    "subject_id": str(cat_phys),
                    "score_percentage": 70.0,
                    "total_questions": 10,
                    "correct_count": 7,
                    "wrong_count": 3,
                    "unanswered_count": 0,
                    "reasons_count": {},
                    "tested_section_ids": [],
                    "sections": [],
                },
            ],
            EXAM_DATE_1,
        ),
        (
            "Exam 2",
            domain.ExamAnalysisId(uuid4()),
            [
                {
                    "subject_id": str(cat_math),
                    "score_percentage": 60.0,
                    "total_questions": 10,
                    "correct_count": 6,
                    "wrong_count": 4,
                    "unanswered_count": 0,
                    "reasons_count": {},
                    "tested_section_ids": [],
                    "sections": [],
                },
            ],
            EXAM_DATE_2,
        ),
    ]

    scores = domain.calculate_period_subject_scores(exam_records)

    # Math: (90.0 * 20 + 60.0 * 10) / 30 = (1800 + 600) / 30 = 80.0
    assert scores[cat_math] == 80.0
    # Physics: 70.0 * 10 / 10 = 70.0
    assert scores[cat_phys] == 70.0


def test_detect_sustained_mastery_subjects_threshold_and_suppression() -> None:
    cat_math = domain.CatalogId(uuid4())
    cat_bio = domain.CatalogId(uuid4())

    scores: dict[domain.CatalogId, float] = {
        cat_math: 84.5,
        cat_bio: 78.0,
    }
    names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_math: ("ریاضی", None),
        cat_bio: ("زیست‌شناسی", None),
    }

    habits = [
        domain.HabitTelemetrySnapshot(
            catalog_id=cat_math,
            planned_minutes=180,
            actual_minutes=230,
            study_minutes=120,
            review_minutes=30,
            video_minutes=15,
            timed_question_minutes=20,
            practice_question_minutes=10,
            educational_question_minutes=25,
            exam_question_minutes=5,
            review_question_minutes=5,
        )
    ]
    habit_summaries: dict[domain.CatalogId, domain.QuestionBlockTelemetrySummary] = {
        cat_math: domain.QuestionBlockTelemetrySummary(
            catalog_id=cat_math,
            total_executed_blocks=5,
            reported_blocks_count=5,
            relevant_attempted=50,
            relevant_seconds=4500,
            total_attempted=150,
            total_correct=130,
        )
    }

    mastery_sections = domain.detect_sustained_mastery_subjects(
        scores,
        catalog_names=names,
        habits=habits,
        habit_summaries=habit_summaries,
        period_days=14,
    )

    # Math (84.5 >= 80) must be detected as sustained mastery with full winning habit blueprint
    assert cat_math in mastery_sections
    math_sec = mastery_sections[cat_math]
    assert math_sec.category is domain.InsightCategory.SUSTAINED_MASTERY
    assert math_sec.pattern_type is domain.PatternType.WINNING_FORMULA
    assert math_sec.recommendation.prescription_type is None
    assert math_sec.recommendation.target_minutes == 0
    assert "حفظ ترکیب برنده" in math_sec.recommendation.action_text
    facts = math_sec.evidence.metrics.diagnostic_facts
    assert facts["accuracy_rate"] == 84.5
    assert facts["total_study_minutes"] == 230
    assert facts["weekly_study_minutes"] == 115
    assert facts["study_minutes"] == 120
    assert facts["review_minutes"] == 30
    assert facts["video_minutes"] == 15
    assert facts["timed_question_minutes"] == 20
    assert facts["practice_question_minutes"] == 10
    assert facts["educational_question_minutes"] == 25
    assert facts["exam_question_minutes"] == 5
    assert facts["review_question_minutes"] == 5
    assert facts["total_attempted_questions"] == 150

    # Bio (78.0 < 80) must NOT have a sustained mastery section
    assert cat_bio not in mastery_sections

    # Flexible period normalization: 230 minutes across a 7-day period = 230 min/week; across 21 days = 77 min/week
    weekly_mastery = domain.detect_sustained_mastery_subjects(
        {cat_math: 84.5},
        catalog_names=names,
        habits=habits,
        habit_summaries=habit_summaries,
        period_days=7,
    )
    assert (
        weekly_mastery[cat_math].evidence.metrics.diagnostic_facts[
            "weekly_study_minutes"
        ]
        == 230
    )
    three_week_mastery = domain.detect_sustained_mastery_subjects(
        {cat_math: 84.5},
        catalog_names=names,
        habits=habits,
        habit_summaries=habit_summaries,
        period_days=21,
    )
    assert (
        three_week_mastery[cat_math].evidence.metrics.diagnostic_facts[
            "weekly_study_minutes"
        ]
        == 77
    )

    # Cold-start mastery (score >= 80% with no habit telemetry) freezes zeroed blueprint cleanly
    cold_start_mastery = domain.detect_sustained_mastery_subjects(
        {cat_math: 88.0},
        catalog_names=names,
        habits=[],
        habit_summaries={},
        period_days=14,
    )
    assert cat_math in cold_start_mastery
    cold_facts = cold_start_mastery[cat_math].evidence.metrics.diagnostic_facts
    assert cold_facts["accuracy_rate"] == 88.0
    assert cold_facts["total_study_minutes"] == 0
    assert cold_facts["weekly_study_minutes"] == 0
    assert cold_facts["study_minutes"] == 0
    assert cold_facts["timed_question_minutes"] == 0
    assert cold_facts["total_attempted_questions"] == 0


def test_proportional_error_rate_ranking_over_raw_count() -> None:
    cat_trig = domain.CatalogId(uuid4())  # مثلثات
    cat_deriv = domain.CatalogId(uuid4())  # مشتق
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    # مثلثات: 3 time-management errors out of 10 questions -> rate = 0.30 (30%)
    sig_trig = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_trig,
        mark_impact=3.0,
        headline="مدیریت زمان در مثلثات",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 3},
        total_questions=10,
        error_rate=0.30,
    )

    # مشتق: 10 forgotten errors out of 100 questions -> rate = 0.10 (10%)
    sig_deriv = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_deriv,
        mark_impact=10.0,
        headline="فراموشی در مشتق",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور بازیابی",
        diagnostic_facts={"forgotten_errors": 10},
        total_questions=100,
        error_rate=0.10,
    )

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_trig: ("مثلثات", None),
        cat_deriv: ("مشتق", None),
    }

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_deriv, sig_trig],
        catalog_names=catalog_names,
        active_patterns_by_catalog={},
        unresolved_locks={},
        suppressed_catalogs=set(),
    )

    # Crucial assertion: Proportional rate ranking puts 30% (مثلثات) BEFORE 10% (مشتق),
    # even though مشتق had 10 raw errors vs 3 for مثلثات!
    assert len(curated) == 2
    assert curated[0].catalog_id == cat_trig
    assert curated[0].computed_error_rate == 0.30
    assert curated[1].catalog_id == cat_deriv
    assert curated[1].computed_error_rate == 0.10


def test_rate_based_outcome_evaluation_in_tracker() -> None:
    # 1. Rate improved from 40% to 25%, even if raw count rose from 4 to 5 (e.g. out of 20 questions)
    outcome_rate_improved = domain.classify_prescription_outcome(
        previous_error_count=4,
        current_error_count=5,
        previous_error_rate=0.40,
        current_error_rate=0.25,
    )
    assert outcome_rate_improved is domain.OutcomeStatus.PARTIALLY_IMPROVED

    # 2. Rate worsened from 20% to 25%, even if raw count dropped from 20 to 5
    outcome_rate_worsened = domain.classify_prescription_outcome(
        previous_error_count=20,
        current_error_count=5,
        previous_error_rate=0.20,
        current_error_rate=0.25,
    )
    assert outcome_rate_worsened is domain.OutcomeStatus.UNRESOLVED

    # 3. Complete error eradication -> IMPROVED
    outcome_zero_errors = domain.classify_prescription_outcome(
        previous_error_count=5,
        current_error_count=0,
        previous_error_rate=0.25,
        current_error_rate=0.0,
    )
    assert outcome_zero_errors is domain.OutcomeStatus.IMPROVED

    # 4. Fallback when baseline error rate is 0.0 uses raw count reduction
    outcome_count_fallback = domain.classify_prescription_outcome(
        previous_error_count=8,
        current_error_count=3,
        current_error_rate=0.15,
        previous_error_rate=0.0,
    )
    assert outcome_count_fallback is domain.OutcomeStatus.PARTIALLY_IMPROVED


def test_resolve_prescription_follow_ups_milestone_liberation() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    empty_patterns: dict[
        tuple[domain.PatternType, domain.CatalogId], domain.StudentPattern
    ] = {}
    empty_prescriptions: list[domain.StudentPrescription] = []
    ledger = domain.StudentHabitLedger(
        id=ledger_id,
        student_id=student_id,
        patterns=empty_patterns,
        prescriptions=empty_prescriptions,
    )

    cat_math = domain.CatalogId(uuid4())
    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_math,
        at=NOW,
    )

    # Completed prescription with successful adherence and improved outcome
    p = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat.id,
        report_id=domain.InsightReportId(uuid4()),
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_math,
        target_minutes=90,
        current_completed_minutes=90,
        compliance_status=domain.ComplianceStatus.COMPLIED,
        outcome_status=domain.OutcomeStatus.IMPROVED,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=6,
        baseline_error_rate=0.30,
        created_at=NOW,
        updated_at=NOW,
    )
    ledger._prescriptions.append(p)

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_math: ("حسابان ۱", "توابع مثلثاتی")
    }
    current_stats: dict[domain.CatalogId, domain.AggregatedCatalogExamStats] = {
        cat_math: {
            "total_questions": 20,
            "poor_time_count": 0,
            "forgotten_count": 1,
            "poor_time_rate": 0.0,
            "forgotten_rate": 0.05,
        }
    }

    follow_ups = domain.resolve_prescription_follow_ups(
        ledger,
        catalog_names=catalog_names,
        current_stats=current_stats,
    )

    # Must generate a milestone section liberating the catalog
    assert len(follow_ups.milestone_sections) == 1
    m_sec = follow_ups.milestone_sections[0]
    assert m_sec.category is domain.InsightCategory.PRESCRIPTION_MILESTONE
    assert m_sec.catalog_id == cat_math
    assert m_sec.recommendation.prescription_type is None
    assert "تثبیت تکنیک آموخته‌شده" in m_sec.recommendation.action_text
    assert m_sec.evidence.chart.data_points == (0.0, 30.0)

    # Must NOT lock the catalog
    assert cat_math not in follow_ups.unresolved_locks


def test_resolve_prescription_follow_ups_continuity_lock_and_ignored_adjustment() -> (
    None
):
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    empty_patterns: dict[
        tuple[domain.PatternType, domain.CatalogId], domain.StudentPattern
    ] = {}
    empty_prescriptions: list[domain.StudentPrescription] = []
    ledger = domain.StudentHabitLedger(
        id=ledger_id,
        student_id=student_id,
        patterns=empty_patterns,
        prescriptions=empty_prescriptions,
    )

    cat_bio = domain.CatalogId(uuid4())
    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_bio,
        at=NOW,
    )

    # Case: Prescription was IGNORED (0 minutes completed) and remained UNRESOLVED
    p = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat.id,
        report_id=domain.InsightReportId(uuid4()),
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        target_catalog_id=cat_bio,
        target_minutes=120,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.IGNORED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        created_at=NOW,
        updated_at=NOW,
    )
    ledger._prescriptions.append(p)

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_bio: ("زیست‌شناسی", "گوارش")
    }

    empty_current_stats: dict[domain.CatalogId, domain.AggregatedCatalogExamStats] = {}

    follow_ups = domain.resolve_prescription_follow_ups(
        ledger,
        catalog_names=catalog_names,
        current_stats=empty_current_stats,
    )
    unresolved_locks = follow_ups.unresolved_locks

    assert len(follow_ups.milestone_sections) == 0
    assert cat_bio in unresolved_locks
    lock = unresolved_locks[cat_bio]
    assert lock.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    assert lock.follow_up.compliance_status is domain.ComplianceStatus.IGNORED
    assert lock.follow_up.outcome_status is domain.OutcomeStatus.UNRESOLVED

    # Now verify Clinical Continuity Lock inside curate_primary_bottlenecks_per_catalog
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    sig_ebbinghaus = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        mark_impact=3.0,
        headline="فراموشی در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="افزایش دوز مرور",
        diagnostic_facts={"forgotten_errors": 3},
        total_questions=20,
        error_rate=0.15,
    )
    # A competing signal with HIGHER error rate
    sig_speed = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_bio,
        mark_impact=8.0,
        headline="مدیریت زمان در زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 8},
        total_questions=20,
        error_rate=0.40,
    )

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_speed, sig_ebbinghaus],
        catalog_names=catalog_names,
        active_patterns_by_catalog={},
        unresolved_locks=unresolved_locks,
        suppressed_catalogs=set(),
    )

    assert len(curated) == 1
    # Locked onto Ebbinghaus even though Speed Deficit had a 40% error rate vs 15%!
    assert curated[0].pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    # Action text is adjusted because previous compliance was IGNORED
    assert "بازگشت آرام به ریتم مطالعه" in curated[0].action_text
    assert (
        curated[0].diagnostic_facts["adaptation_reason"]
        == "MICRO_DOSING_RESTART"
    )
    # Diagnostic facts preserve clinical follow-up tracking
    assert (
        curated[0].diagnostic_facts["prior_prescription_type"]
        == domain.PrescriptionType.INCREASE_REVIEW_DOSAGE.value
    )
    assert (
        curated[0].diagnostic_facts["prior_compliance_status"]
        == domain.ComplianceStatus.IGNORED.value
    )
    assert (
        curated[0].diagnostic_facts["prior_outcome_status"]
        == domain.OutcomeStatus.UNRESOLVED.value
    )


def test_curate_primary_bottlenecks_suppression_for_sustained_mastery() -> None:
    cat_math = domain.CatalogId(uuid4())
    cat_bio = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )

    sig_math = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_math,
        mark_impact=2.0,
        headline="مدیریت زمان ریاضی",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زماندار",
        diagnostic_facts={"time_management_errors": 2},
        total_questions=20,
        error_rate=0.10,
    )
    sig_bio = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_bio,
        mark_impact=5.0,
        headline="فراموشی زیست",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        action_text="مرور",
        diagnostic_facts={"forgotten_errors": 5},
        total_questions=20,
        error_rate=0.25,
    )

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_math: ("ریاضی", None),
        cat_bio: ("زیست‌شناسی", None),
    }

    # Math is suppressed because it reached Sustained Mastery >= 80%
    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig_math, sig_bio],
        catalog_names=catalog_names,
        active_patterns_by_catalog={},
        unresolved_locks={},
        suppressed_catalogs={cat_math},
    )

    assert len(curated) == 1
    assert curated[0].catalog_id == cat_bio


def test_build_hierarchical_subject_groups_with_silent_filter() -> None:
    cat_subject_math = domain.CatalogId(uuid4())
    cat_subject_bio = domain.CatalogId(uuid4())
    cat_topic_ecology = domain.CatalogId(uuid4())
    cat_subject_phys = domain.CatalogId(uuid4())

    names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_subject_math: ("ریاضی", None),
        cat_subject_bio: ("زیست‌شناسی", None),
        cat_topic_ecology: ("زیست‌شناسی", "اکولوژی"),
        cat_subject_phys: ("فیزیک", None),
    }
    subject_scores: dict[domain.CatalogId, float] = {
        cat_subject_math: 85.0,
        cat_subject_bio: 72.0,
        cat_subject_phys: 65.0,
    }
    topic_to_subject: dict[domain.CatalogId, domain.CatalogId] = {
        cat_topic_ecology: cat_subject_bio,
    }

    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    dummy_metrics = domain.EvidenceMetrics(
        student_value=1.0,
        recommended_value=2.0,
        mark_impact=1.0,
        stability=domain.PatternStability.PERSISTENT,
        triggered_exams=(),
        clean_exams=(),
        diagnostic_facts={},
    )
    dummy_rec = domain.RecommendationCard(
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        confidence_level=domain.ConfidenceLevel.CONFIRMED,
        repetition_count=1,
        action_text="تمرین",
        target_minutes=30,
    )

    sec_math_mastery = domain.InsightReportSection(
        section_id="math_mastery",
        category=domain.InsightCategory.SUSTAINED_MASTERY,
        pattern_type=domain.PatternType.WINNING_FORMULA,
        catalog_id=cat_subject_math,
        headline="تسلط در ریاضی",
        narrative="",
        evidence=domain.EvidenceCard(
            chart=dummy_chart, metrics=dummy_metrics, historical_comparison=""
        ),
        recommendation=dummy_rec,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_subject_math,
    )
    sec_bio_bottleneck = domain.InsightReportSection(
        section_id="bio_bottleneck",
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_topic_ecology,
        headline="مدیریت زمان در اکولوژی",
        narrative="",
        evidence=domain.EvidenceCard(
            chart=dummy_chart, metrics=dummy_metrics, historical_comparison=""
        ),
        recommendation=dummy_rec,
        catalog_scope=domain.CatalogScope.SECTION,
        subject_id=cat_subject_bio,
    )

    subject_groups = domain.build_hierarchical_subject_groups(
        sections=[sec_math_mastery, sec_bio_bottleneck],
        subject_scores=subject_scores,
        catalog_names=names,
        catalog_to_parent_subject=topic_to_subject,
    )

    # Silent filter: Physics has 0 sections, so it must be omitted!
    assert len(subject_groups) == 2
    sg_ids = {sg.subject_id for sg in subject_groups}
    assert cat_subject_math in sg_ids
    assert cat_subject_bio in sg_ids
    assert cat_subject_phys not in sg_ids

    # Ecology section is nested under Biology subject group
    bio_sg = next(sg for sg in subject_groups if sg.subject_id == cat_subject_bio)
    assert len(bio_sg.sections) == 1
    assert bio_sg.sections[0].section_id == "bio_bottleneck"
    assert bio_sg.score_percentage == 72.0


def test_assemble_structured_report_hierarchical_integration() -> None:
    cat_subject = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=1.0
    )
    dummy_metrics = domain.EvidenceMetrics(
        student_value=1.0,
        recommended_value=2.0,
        mark_impact=1.0,
        stability=domain.PatternStability.PERSISTENT,
        triggered_exams=(),
        clean_exams=(),
        diagnostic_facts={},
    )
    dummy_rec = domain.RecommendationCard(
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        confidence_level=domain.ConfidenceLevel.CONFIRMED,
        repetition_count=1,
        action_text="تمرین",
        target_minutes=30,
    )

    sec_bottleneck = domain.InsightReportSection(
        section_id="sec_1",
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_subject,
        headline="مدیریت زمان",
        narrative="",
        evidence=domain.EvidenceCard(
            chart=dummy_chart, metrics=dummy_metrics, historical_comparison=""
        ),
        recommendation=dummy_rec,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_subject,
    )
    sec_milestone = domain.InsightReportSection(
        section_id="sec_2",
        category=domain.InsightCategory.PRESCRIPTION_MILESTONE,
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_subject,
        headline="دستاورد مرور",
        narrative="",
        evidence=domain.EvidenceCard(
            chart=dummy_chart, metrics=dummy_metrics, historical_comparison=""
        ),
        recommendation=dummy_rec,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_subject,
    )
    sec_mastery = domain.InsightReportSection(
        section_id="sec_3",
        category=domain.InsightCategory.SUSTAINED_MASTERY,
        pattern_type=domain.PatternType.WINNING_FORMULA,
        catalog_id=cat_subject,
        headline="تسلط کامل",
        narrative="",
        evidence=domain.EvidenceCard(
            chart=dummy_chart, metrics=dummy_metrics, historical_comparison=""
        ),
        recommendation=dummy_rec,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_subject,
    )

    subject_group = domain.InsightSubjectGroup(
        subject_id=cat_subject,
        subject_name="شیمی",
        score_percentage=82.0,
        overview_narrative="",
        sections=(sec_bottleneck, sec_milestone, sec_mastery),
    )

    report_payload = domain.assemble_structured_report(
        sections=[sec_bottleneck, sec_milestone, sec_mastery],
        general_narrative="گزارش جامع تحلیلی دوره",
        section_narratives={
            "sec_1": "تحلیل زمان",
            "sec_2": "تحلیل دستاورد",
            "sec_3": "تحلیل تسلط",
        },
        has_habit_telemetry=True,
        subjects=[subject_group],
        subject_overviews={str(cat_subject): "عملکرد درخشان در شیمی"},
    )

    assert report_payload.general_narrative == "گزارش جامع تحلیلی دوره"
    assert report_payload.summary.total_bottlenecks == 1
    assert report_payload.summary.total_milestones == 1
    assert report_payload.summary.total_masteries == 1
    assert len(report_payload.subjects) == 1
    assert report_payload.subjects[0].overview_narrative == "عملکرد درخشان در شیمی"
    assert len(report_payload.subjects[0].sections) == 3
    assert report_payload.subjects[0].sections[0].narrative == "تحلیل زمان"
