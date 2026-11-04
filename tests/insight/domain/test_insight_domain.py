from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from src.modules.insight import domain

NOW = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)
START_DATE = date(2026, 10, 1)
END_DATE = date(2026, 10, 14)


def make_subject_snapshot(
    *,
    catalog_id: domain.CatalogId | None = None,
    total_questions: int = 20,
    correct_count: int = 15,
    wrong_count: int = 4,
    unanswered_count: int = 1,
    accuracy_rate: float = 0.75,
    reasons_count: domain.ReasonsCountDict | None = None,
    exam_analysis_id: domain.ExamAnalysisId | None = None,
    exam_title: str = "Test Exam",
    subject_weight: float = 1.0,
) -> domain.ExamSubjectSnapshot:
    return domain.ExamSubjectSnapshot(
        catalog_id=catalog_id or domain.CatalogId(uuid4()),
        total_questions=total_questions,
        correct_count=correct_count,
        wrong_count=wrong_count,
        unanswered_count=unanswered_count,
        accuracy_rate=accuracy_rate,
        reasons_count=reasons_count if reasons_count is not None else {},
        exam_analysis_id=exam_analysis_id or domain.ExamAnalysisId(uuid4()),
        exam_title=exam_title,
        subject_weight=subject_weight,
    )


def make_habit_snapshot(
    *,
    catalog_id: domain.CatalogId | None = None,
    planned_minutes: int = 120,
    actual_minutes: int = 110,
    study_minutes: int = 60,
    review_minutes: int = 20,
    video_minutes: int = 0,
    timed_question_minutes: int = 10,
    practice_question_minutes: int = 20,
) -> domain.HabitTelemetrySnapshot:
    return domain.HabitTelemetrySnapshot(
        catalog_id=catalog_id or domain.CatalogId(uuid4()),
        planned_minutes=planned_minutes,
        actual_minutes=actual_minutes,
        study_minutes=study_minutes,
        review_minutes=review_minutes,
        video_minutes=video_minutes,
        timed_question_minutes=timed_question_minutes,
        practice_question_minutes=practice_question_minutes,
    )


def make_structured_payload() -> domain.StructuredReportPayload:
    cat_id = domain.CatalogId(uuid4())
    chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON,
        student_value=12.0,
        recommended_value=35.0,
        unit="PERCENT",
        labels=("شما", "پیشنهادی"),
        data_points=(12.0, 35.0),
    )
    evidence_metrics = domain.EvidenceMetrics(
        student_value=12.0,
        recommended_value=35.0,
        mark_impact=5.0,
        stability=domain.PatternStability.PERSISTENT,
        triggered_exams=("آزمون ۱",),
        clean_exams=(),
        diagnostic_facts={
            "unreported_blocks_count": 0,
            "pace_ratio": None,
        },
    )
    evidence = domain.EvidenceCard(
        chart=chart,
        metrics=evidence_metrics,
        historical_comparison="بهبود نسبت به دوره قبل",
    )
    recommendation = domain.RecommendationCard(
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        confidence_level=domain.ConfidenceLevel.CONFIRMED,
        repetition_count=2,
        action_text="اضافه کردن ۱ باکس تست زمان‌دار",
        target_minutes=45,
    )
    section = domain.InsightReportSection(
        section_id="speed_deficit_1",
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        headline="کنترل زمان",
        narrative="توضیحات عملکرد",
        evidence=evidence,
        recommendation=recommendation,
    )
    summary = domain.ReportSummaryPayload(
        total_superpowers=0,
        total_bottlenecks=1,
        has_habit_telemetry=True,
    )
    return domain.StructuredReportPayload(
        general_narrative="علی جان، روند پیشرفت دو هفته اخیر شما قابل تقدیر است.",
        summary=summary,
        sections=(section,),
    )


def make_empty_summary() -> domain.ReportSummaryPayload:
    return domain.ReportSummaryPayload(
        total_superpowers=0,
        total_bottlenecks=0,
        has_habit_telemetry=True,
    )


# ==========================================
# 1. Directional Delta & Heuristic Rules Tests
# ==========================================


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


def test_evaluate_speed_deficit_triggered() -> None:
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 3}, subject_weight=2.0
    )
    # Total minutes = 60 + 20 + 10 = 90. Timed = 10 -> ratio = 11.1% (< 25%)
    habit = make_habit_snapshot(
        study_minutes=60,
        review_minutes=20,
        timed_question_minutes=10,
        practice_question_minutes=0,
    )

    signal = domain.evaluate_speed_deficit(subject, habit)
    assert signal is not None
    assert signal.category is domain.InsightCategory.BOTTLENECK
    assert signal.pattern_type is domain.PatternType.SPEED_DEFICIT
    assert signal.mark_impact == 6.0
    assert signal.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
    assert signal.target_minutes == 45


def test_evaluate_speed_deficit_not_triggered_when_pace_is_fast_or_standard() -> None:
    subject = make_subject_snapshot(reasons_count={"POOR_TIME_MANAGEMENT": 3})
    # Biology standard pace = 60s. Student solved 20 questions in 1000s -> 50s/q (pace_ratio = 0.83 <= 1.0)
    summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=2,
        reported_blocks_count=2,
        educational_attempted=0,
        educational_correct=0,
        relevant_attempted=20,
        relevant_correct=15,
        relevant_seconds=1000,
    )
    signal = domain.evaluate_speed_deficit(
        subject,
        habit_summary=summary,
        subject_name="زیست‌شناسی",
    )
    assert signal is None


def test_evaluate_ebbinghaus_decay_triggered() -> None:
    subject = make_subject_snapshot(reasons_count={"FORGOTTEN": 4}, subject_weight=1.5)
    habit = make_habit_snapshot(review_minutes=15)  # < 45 min

    signal = domain.evaluate_ebbinghaus_decay(subject, habit)
    assert signal is not None
    assert signal.category is domain.InsightCategory.BOTTLENECK
    assert signal.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
    assert signal.mark_impact == 6.0
    assert signal.prescription_type is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE


def test_evaluate_ebbinghaus_decay_not_triggered_when_review_adequate() -> None:
    subject = make_subject_snapshot(reasons_count={"FORGOTTEN": 4})
    habit = make_habit_snapshot(review_minutes=60)  # >= 45 min

    signal = domain.evaluate_ebbinghaus_decay(subject, habit)
    assert signal is None


def test_evaluate_winning_formula_breakthrough() -> None:
    subject = make_subject_snapshot(
        accuracy_rate=0.85, correct_count=17, subject_weight=1.0
    )
    habit = make_habit_snapshot()

    # Baseline was 0.70, current is 0.85 (+15% gain >= 10%)
    signal = domain.evaluate_winning_formula(subject, habit, baseline_accuracy=0.70)
    assert signal is not None
    assert signal.category is domain.InsightCategory.SUPERPOWER
    assert signal.pattern_type is domain.PatternType.WINNING_FORMULA
    assert signal.prescription_type is None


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


# ==========================================
# 2. InsightReport Aggregate Root Tests
# ==========================================


def test_create_report_validates_invariants() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    with pytest.raises(domain.InvalidPeriodWindowError):
        domain.InsightReport.create(
            id=report_id,
            student_id=student_id,
            period_start_date=END_DATE,
            period_end_date=START_DATE,
            exam_analysis_ids=(exam_id,),
            has_habit_telemetry=True,
            at=NOW,
        )

    with pytest.raises(domain.EmptyExamAnalysisListError):
        domain.InsightReport.create(
            id=report_id,
            student_id=student_id,
            period_start_date=START_DATE,
            period_end_date=END_DATE,
            exam_analysis_ids=(),
            has_habit_telemetry=True,
            at=NOW,
        )


def test_report_lifecycle_attach_narrative_with_counselor() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport.create(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        has_habit_telemetry=True,
        at=NOW,
    )
    payload = make_structured_payload()
    report.attach_narrative(payload=payload, has_assigned_counselor=True, at=NOW)

    assert report.status is domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW
    assert report.general_narrative == payload.general_narrative
    assert report.summary == payload.summary
    assert report.sections == payload.sections

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportAwaitingCounselor)
    assert events[0].report_id == report_id


def test_report_lifecycle_attach_narrative_unassigned_student() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport.create(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        has_habit_telemetry=True,
        at=NOW,
    )

    payload = make_structured_payload()
    report.attach_narrative(payload=payload, has_assigned_counselor=False, at=NOW)

    assert report.status is domain.InsightReportStatus.PUBLISHED
    assert report.published_at == NOW

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportPublished)
    assert events[0].is_auto_released is False


def test_report_counselor_approve() -> None:
    student_id = domain.UserId(uuid4())
    counselor_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
    )

    report.approve(counselor_id=counselor_id, at=NOW)

    assert report.status is domain.InsightReportStatus.PUBLISHED
    assert report.reviewed_by_user_id == counselor_id
    assert report.published_at == NOW

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportPublished)
    assert events[0].is_auto_released is False


def test_report_counselor_reject() -> None:
    student_id = domain.UserId(uuid4())
    counselor_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
    )

    report.reject(counselor_id=counselor_id, at=NOW)

    assert report.status is domain.InsightReportStatus.REJECTED
    assert report.reviewed_by_user_id == counselor_id
    assert report.published_at is None
    assert len(report.collect_events()) == 0


def test_report_auto_release_sla() -> None:
    student_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
    )

    report.auto_release_sla(at=NOW)

    assert report.status is domain.InsightReportStatus.EXPIRED_AUTO_PUBLISHED
    assert report.published_at == NOW

    events = report.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.InsightReportPublished)
    assert events[0].is_auto_released is True


def test_report_immutability_guards() -> None:
    student_id = domain.UserId(uuid4())
    counselor_id = domain.UserId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    exam_id = domain.ExamAnalysisId(uuid4())

    report = domain.InsightReport(
        id=report_id,
        student_id=student_id,
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        exam_analysis_ids=(exam_id,),
        status=domain.InsightReportStatus.PUBLISHED,
        general_narrative="Text",
        summary=make_empty_summary(),
        sections=(),
        has_habit_telemetry=True,
        created_at=NOW,
        updated_at=NOW,
        published_at=NOW,
    )

    with pytest.raises(domain.ReportImmutableError):
        report.approve(counselor_id=counselor_id, at=NOW)

    with pytest.raises(domain.ReportImmutableError):
        report.reject(counselor_id=counselor_id, at=NOW)

    with pytest.raises(domain.ReportImmutableError):
        report.auto_release_sla(at=NOW)


# ==========================================
# 3. StudentHabitLedger & Pattern Tracker Tests
# ==========================================


def test_pattern_2_strike_confirmation() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    cat_id = domain.CatalogId(uuid4())

    # Strike 1: EMERGING
    p1 = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert p1.status is domain.PatternStatus.EMERGING
    assert p1.occurrences_count == 1

    # Strike 2: CONFIRMED
    p2 = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert p2 is p1
    assert p2.status is domain.PatternStatus.CONFIRMED
    assert p2.occurrences_count == 2


def test_pattern_2_clean_exam_resolution() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    cat_id = domain.CatalogId(uuid4())

    # Create confirmed pattern
    p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    p.register_occurrence(NOW)
    assert p.occurrences_count == 2

    # Clean exam 1 -> still not resolved
    resolved = ledger.record_clean_exam(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert not resolved
    assert p.consecutive_clean_count == 1

    # Clean exam 2 -> RESOLVED!
    resolved = ledger.record_clean_exam(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert resolved
    assert p.status is domain.PatternStatus.RESOLVED
    assert p.consecutive_clean_count == 2


def test_prescription_compliance_progress() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    cat_id = domain.CatalogId(uuid4())
    pattern_id = domain.PatternTrackerId(uuid4())

    prescription: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pattern_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=90,
        at=NOW,
    )

    assert prescription.target_minutes == 90
    assert prescription.current_completed_minutes == 0

    # Step 1: 45 minutes completed
    ledger.increment_prescription_progress(target_catalog_id=cat_id, minutes=45, at=NOW)
    assert prescription.current_completed_minutes == 45

    # Step 2: another 45 minutes -> 90 reached -> COMPLIED!
    ledger.increment_prescription_progress(target_catalog_id=cat_id, minutes=45, at=NOW)
    assert prescription.current_completed_minutes == 90
    assert prescription.compliance_status is domain.ComplianceStatus.COMPLIED


def test_prescription_lifecycle_domain_transitions() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())

    # Case 1: Evaluate compliance with 0 minutes -> IGNORED
    p1 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        student_id=student_id,
        pattern_id=pat_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        created_at=NOW,
        updated_at=NOW,
    )
    p1.evaluate_compliance(NOW)
    assert p1.compliance_status is domain.ComplianceStatus.IGNORED
    assert p1.evaluated_at == NOW

    # Case 2: Evaluate compliance with partial minutes -> PARTIALLY_COMPLIED
    p2 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        student_id=student_id,
        pattern_id=pat_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=30,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        created_at=NOW,
        updated_at=NOW,
    )
    p2.evaluate_compliance(NOW)
    assert p2.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p2.evaluated_at == NOW

    # Case 3: Outcome evaluation -> IMPROVED, PARTIALLY_IMPROVED, and UNRESOLVED
    p2.evaluate_outcome(status=domain.OutcomeStatus.IMPROVED, at=NOW)
    assert p2.outcome_status is domain.OutcomeStatus.IMPROVED

    p1.evaluate_outcome(status=domain.OutcomeStatus.UNRESOLVED, at=NOW)
    assert p1.outcome_status is domain.OutcomeStatus.UNRESOLVED

    # Case 4: classify_prescription_outcome policy
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7, current_error_count=0
        )
        is domain.OutcomeStatus.IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7, current_error_count=2
        )
        is domain.OutcomeStatus.PARTIALLY_IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7, current_error_count=7
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=None, current_error_count=3
        )
        is domain.OutcomeStatus.UNRESOLVED
    )

    # Case 4: Cancel -> IGNORED
    p3 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        student_id=student_id,
        pattern_id=pat_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        created_at=NOW,
        updated_at=NOW,
    )
    p3.cancel(NOW)
    assert p3.compliance_status is domain.ComplianceStatus.IGNORED


def test_record_exam_analysis_nudge() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    ledger.record_exam_analysis_nudge(
        period_start_date=START_DATE,
        period_end_date=END_DATE,
        study_minutes=450,
        at=NOW,
    )

    events = ledger.collect_events()
    assert len(events) == 1
    assert isinstance(events[0], domain.StudentExamAnalysisNudgeRequested)
    assert events[0].student_id == student_id
    assert events[0].study_minutes == 450


def test_speed_deficit_unreported_blocks_triggers_encouragement() -> None:
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 4}, subject_weight=1.0
    )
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
    assert "زمان نقصانی" in sig_t1.action_text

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
    assert "ضربدر و منها" in sig_t2.action_text

    # Case Tier 3: 20 questions in 2400s -> 120s/q (120/60 = 2.0x -> Tier 3)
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
    assert (
        sig_t3.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert sig_t3.target_minutes == 90
    assert "زمان آزاد" in sig_t3.action_text


def test_speed_deficit_foundational_mastery_progression_with_previous_prescription() -> (
    None
):
    subject = make_subject_snapshot(
        reasons_count={"POOR_TIME_MANAGEMENT": 3}, subject_weight=1.0
    )
    # Student had pending STRENGTHEN_FOUNDATIONAL_PRACTICE.
    # Educational: 20 attempted, 16 correct (80%).
    # Timed/Practice: 10 attempted, 4 correct (40%).
    # Total attempted = 30, total correct = 20 -> Overall accuracy = 20/30 = 66.7% >= 50%
    # Relevant timing: 10 questions in 800s -> 80s/q on 60s Biology (pace ratio 1.33x -> Tier 2)
    summary = domain.QuestionBlockTelemetrySummary(
        catalog_id=subject.catalog_id,
        total_executed_blocks=3,
        reported_blocks_count=3,
        educational_attempted=20,
        educational_correct=16,
        relevant_attempted=10,
        relevant_correct=4,
        relevant_seconds=800,
        total_attempted=30,
        total_correct=20,
    )

    # 1. When has_pending_foundational_prescription=True, combined 66.7% passes foundational gate!
    # Evaluates pace: 80s/60s = 1.33x -> Tier 2 ADD_TIMED_TESTS!
    sig_passed = domain.evaluate_speed_deficit(
        subject,
        habit_summary=summary,
        subject_name="زیست‌شناسی",
        has_pending_foundational_prescription=True,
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
        educational_attempted=20,
        educational_correct=8,
        relevant_attempted=10,
        relevant_correct=2,
        relevant_seconds=800,
        total_attempted=30,
        total_correct=10,
    )
    sig_continued = domain.evaluate_speed_deficit(
        subject,
        habit_summary=low_overall_summary,
        subject_name="زیست‌شناسی",
        has_pending_foundational_prescription=True,
    )
    assert sig_continued is not None
    assert (
        sig_continued.prescription_type
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert sig_continued.chart.student_value == 33.3
