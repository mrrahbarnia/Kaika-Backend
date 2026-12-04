"""Tests for StudentPrescription lifecycle, compliance tracking, and pattern resolution."""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from src.modules.insight import domain

from .support import NOW


def _make_ledger(student_id: domain.UserId) -> domain.StudentHabitLedger:
    patterns: dict[
        tuple[domain.PatternType, domain.CatalogId], domain.StudentPattern
    ] = {}
    prescriptions: list[domain.StudentPrescription] = []
    return domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
        patterns=patterns,
        prescriptions=prescriptions,
    )


def test_pattern_2_strike_confirmation() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())

    # Strike 1: EMERGING
    p1 = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    assert p1.status is domain.PatternStatus.EMERGING
    assert p1.occurrences_count == 1

    # Strike 2: CONFIRMED
    p2 = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    assert p2 is p1
    assert p2.status is domain.PatternStatus.CONFIRMED
    assert p2.occurrences_count == 2


def test_pattern_2_clean_exam_resolution() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())

    # Create confirmed pattern
    p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    p.register_occurrence(NOW)
    assert p.occurrences_count == 2

    # Clean exam 1 -> still not resolved
    resolved = ledger.record_clean_period(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert not resolved
    assert p.consecutive_clean_count == 1

    # Clean exam 2 -> RESOLVED!
    resolved = ledger.record_clean_period(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert resolved
    assert p.status is domain.PatternStatus.RESOLVED
    assert p.consecutive_clean_count == 2


def test_pattern_clean_exam_streak_reset() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())

    p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    # Clean exam 1
    ledger.record_clean_period(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert p.consecutive_clean_count == 1

    # Intervening exam with errors resets clean streak
    reset = ledger.reset_clean_count(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
    )
    assert reset is True
    assert p.consecutive_clean_count == 0
    assert p.status is not domain.PatternStatus.RESOLVED

    # Calling reset again when 0 returns False (no change)
    assert (
        ledger.reset_clean_count(
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=cat_id,
        )
        is False
    )


def test_pattern_resolved_relapse_reactivation() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())

    # Create pattern and escalate to CONFIRMED
    p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    p.register_occurrence(NOW)
    assert p.occurrences_count == 2

    # Two clean exams resolve it
    ledger.record_clean_period(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    ledger.record_clean_period(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    assert p.status is domain.PatternStatus.RESOLVED
    assert p.resolved_at is not None

    # Relapse: Pattern is re-detected later!
    relapsed_p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    assert relapsed_p is p  # Same stable master tracker identity preserved
    assert relapsed_p.id == p.id
    status_after_relapse: domain.PatternStatus = relapsed_p.status
    assert status_after_relapse is domain.PatternStatus.CONFIRMED
    assert relapsed_p.occurrences_count == 3
    assert relapsed_p.consecutive_clean_count == 0
    assert relapsed_p.resolved_at is None

    # Relapse reactivation verification via register_occurrence
    relapsed_p.record_clean_period(NOW)
    relapsed_p.record_clean_period(NOW)
    status_after_clean: domain.PatternStatus = relapsed_p.status
    assert status_after_clean is domain.PatternStatus.RESOLVED

    relapsed_p.register_occurrence(NOW)
    status_after_reactivate: domain.PatternStatus = relapsed_p.status
    assert status_after_reactivate is domain.PatternStatus.CONFIRMED
    assert relapsed_p.occurrences_count == 4
    assert relapsed_p.resolved_at is None


def test_prescription_compliance_progress() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)

    cat_id = domain.CatalogId(uuid4())
    pattern_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    prescription: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pattern_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=90,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    assert prescription.target_minutes == 90
    assert prescription.current_completed_minutes == 0

    # Step 1: 45 minutes completed
    ledger.increment_prescription_progress(
        target_catalog_ids=frozenset({cat_id}),
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        minutes=45,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 45

    # Step 2: another 45 minutes -> 90 reached -> COMPLIED!
    ledger.increment_prescription_progress(
        target_catalog_ids=frozenset({cat_id}),
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        minutes=45,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 90
    assert prescription.compliance_status is domain.ComplianceStatus.COMPLIED


def test_prescription_lifecycle_domain_transitions() -> None:
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    # Case 1: Evaluate compliance with 0 minutes -> IGNORED
    p1 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=5,
        baseline_error_rate=0.25,
        created_at=NOW,
        updated_at=NOW,
    )
    p1.evaluate_compliance(NOW)
    assert p1.compliance_status is domain.ComplianceStatus.IGNORED
    assert p1.evaluated_at == NOW

    # Case 2: Evaluate compliance with partial minutes -> PARTIALLY_COMPLIED
    p2 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=30,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=5,
        baseline_error_rate=0.25,
        created_at=NOW,
        updated_at=NOW,
    )
    p2.evaluate_compliance(NOW)
    assert p2.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p2.evaluated_at == NOW

    # Case 3: Outcome evaluation -> IMPROVED, PARTIALLY_IMPROVED, and UNRESOLVED
    p2.record_outcome(status=domain.OutcomeStatus.IMPROVED, at=NOW)
    assert p2.outcome_status is domain.OutcomeStatus.IMPROVED

    p1.record_outcome(status=domain.OutcomeStatus.UNRESOLVED, at=NOW)
    assert p1.outcome_status is domain.OutcomeStatus.UNRESOLVED

    # Case 4: classify_prescription_outcome policy
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7,
            previous_error_rate=0.35,
            current_error_count=0,
            current_error_rate=0.0,
        )
        is domain.OutcomeStatus.IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7,
            previous_error_rate=0.35,
            current_error_count=2,
            current_error_rate=0.10,
        )
        is domain.OutcomeStatus.PARTIALLY_IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7,
            previous_error_rate=0.35,
            current_error_count=7,
            current_error_rate=0.35,
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=3,
            previous_error_rate=0.0,
            current_error_count=3,
            current_error_rate=0.15,
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=4,
            previous_error_rate=0.20,
            current_error_count=2,
            current_error_rate=0.10,
        )
        is domain.OutcomeStatus.PARTIALLY_IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=2,
            previous_error_rate=0.10,
            current_error_count=2,
            current_error_rate=0.15,
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=4,
            previous_error_rate=0.20,
            current_error_count=0,
            current_error_rate=0.0,
        )
        is domain.OutcomeStatus.IMPROVED
    )

    # Case 5: Cancel -> IGNORED
    p3 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        created_at=NOW,
        updated_at=NOW,
    )
    p3.cancel(NOW)
    assert p3.compliance_status is domain.ComplianceStatus.IGNORED
    assert p3.outcome_status is domain.OutcomeStatus.NOT_EVALUATED


def test_resolve_credited_prescription_type_mappings() -> None:
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.TIMED,
        )
        is domain.PrescriptionType.ADD_TIMED_TESTS
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
        )
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.PRACTICE,
        )
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.EXAM,
        )
        is None
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=None,
        )
        is None
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.REVIEW,
            question_mode=None,
        )
        is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.STUDY,
            question_mode=None,
        )
        is None
    )
    assert (
        domain.resolve_credited_prescription_type(
            block_kind=domain.TelemetryBlockKind.VIDEO,
            question_mode=None,
        )
        is None
    )


def test_strengthen_foundational_practice_compliance_progress() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    prescription: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        target_catalog_id=cat_id,
        target_minutes=90,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    remedy = domain.resolve_credited_prescription_type(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
    )
    assert remedy is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE

    ledger.increment_prescription_progress(
        target_catalog_ids=frozenset({cat_id}),
        prescription_type=remedy,
        minutes=50,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 50

    ledger.increment_prescription_progress(
        target_catalog_ids=frozenset({cat_id}),
        prescription_type=remedy,
        minutes=35,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 85
    assert prescription.compliance_status is domain.ComplianceStatus.COMPLIED


def test_close_expired_prescriptions_extended_horizon_for_anchor_pre_exam_review() -> (
    None
):
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    created_at = NOW - timedelta(days=16)
    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=created_at,
    )

    p_timed: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        at=created_at,
    )

    p_anchor: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        at=created_at,
    )

    cutoff_at = NOW - timedelta(days=2)
    expired = ledger.close_expired_prescriptions_before(
        cutoff_at=cutoff_at,
        evaluated_at=NOW,
        tested_catalog_ids=frozenset(),
    )

    assert p_timed in expired
    assert p_timed.compliance_status is domain.ComplianceStatus.IGNORED
    assert p_timed.outcome_status is domain.OutcomeStatus.NOT_EVALUATED

    # Anchor prescription is only 5 days old (< 30-day fixed calendar horizon) -> stays alive
    # even across short 4-day admin-triggered periods.
    assert p_anchor not in expired
    status_pending: domain.ComplianceStatus = p_anchor.compliance_status
    assert status_pending is domain.ComplianceStatus.PENDING
    assert p_anchor.outcome_status is domain.OutcomeStatus.PENDING

    # Even 20 days after creation (which would have expired under old period_start - 14d
    # during short periods), anchor still survives until the full 30-day horizon elapses.
    mid_eval = created_at + timedelta(days=20)
    expired_mid = ledger.close_expired_prescriptions_before(
        cutoff_at=mid_eval - timedelta(days=4),
        evaluated_at=mid_eval,
        tested_catalog_ids=frozenset(),
    )
    assert p_anchor not in expired_mid
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING

    final_eval = created_at + timedelta(days=31)
    expired_final = ledger.close_expired_prescriptions_before(
        cutoff_at=final_eval - timedelta(days=4),
        evaluated_at=final_eval,
        tested_catalog_ids=frozenset(),
    )

    assert p_anchor in expired_final
    status_ignored: domain.ComplianceStatus = p_anchor.compliance_status
    outcome_final: domain.OutcomeStatus = p_anchor.outcome_status
    assert status_ignored is domain.ComplianceStatus.IGNORED
    assert outcome_final is domain.OutcomeStatus.NOT_EVALUATED


def test_therapeutic_dosage_90_percent_boundary_conditions() -> None:
    assert not domain.is_prescription_complied(completed_minutes=53, target_minutes=60)
    assert (
        domain.classify_prescription_compliance(completed_minutes=53, target_minutes=60)
        is domain.ComplianceStatus.PARTIALLY_COMPLIED
    )
    assert domain.is_prescription_complied(completed_minutes=54, target_minutes=60)
    assert (
        domain.classify_prescription_compliance(completed_minutes=54, target_minutes=60)
        is domain.ComplianceStatus.COMPLIED
    )
    assert not domain.is_prescription_complied(completed_minutes=40, target_minutes=45)
    assert (
        domain.classify_prescription_compliance(completed_minutes=40, target_minutes=45)
        is domain.ComplianceStatus.PARTIALLY_COMPLIED
    )
    assert domain.is_prescription_complied(completed_minutes=41, target_minutes=45)
    assert (
        domain.classify_prescription_compliance(completed_minutes=41, target_minutes=45)
        is domain.ComplianceStatus.COMPLIED
    )
    assert (
        domain.classify_prescription_compliance(completed_minutes=0, target_minutes=60)
        is domain.ComplianceStatus.IGNORED
    )


def test_prescription_target_minutes_validation() -> None:
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    with pytest.raises(domain.InvalidPrescriptionTargetError):
        domain.StudentPrescription(
            id=domain.PrescriptionId(uuid4()),
            pattern_id=pat_id,
            report_id=report_id,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            target_catalog_id=cat_id,
            target_minutes=0,
            current_completed_minutes=0,
            compliance_status=domain.ComplianceStatus.PENDING,
            outcome_status=domain.OutcomeStatus.PENDING,
            activation_status=domain.PrescriptionActivationStatus.ACTIVE,
            baseline_error_count=2,
            baseline_error_rate=0.10,
            created_at=NOW,
            updated_at=NOW,
        )

    with pytest.raises(domain.InvalidPrescriptionTargetError):
        domain.StudentPrescription(
            id=domain.PrescriptionId(uuid4()),
            pattern_id=pat_id,
            report_id=report_id,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            target_catalog_id=cat_id,
            target_minutes=-15,
            current_completed_minutes=0,
            compliance_status=domain.ComplianceStatus.PENDING,
            outcome_status=domain.OutcomeStatus.PENDING,
            activation_status=domain.PrescriptionActivationStatus.ACTIVE,
            baseline_error_count=2,
            baseline_error_rate=0.10,
            created_at=NOW,
            updated_at=NOW,
        )


def test_supersede_pending_prescriptions_for_pattern() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _make_ledger(student_id)
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    p1 = ledger.add_prescription(
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        at=NOW,
    )
    p1.increment_progress(30, NOW)

    diff_pat_id = domain.PatternTrackerId(uuid4())
    p2 = ledger.add_prescription(
        pattern_id=diff_pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        at=NOW,
    )

    superseded = ledger.supersede_pending_prescriptions_for_pattern(pat_id, at=NOW)
    assert superseded == [p1]
    assert p1.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p1.outcome_status is domain.OutcomeStatus.NOT_EVALUATED
    assert p1.evaluated_at == NOW
    assert p2.compliance_status is domain.ComplianceStatus.PENDING
    assert p2.outcome_status is domain.OutcomeStatus.PENDING


def test_prescription_progress_lock_once_complied_or_ignored() -> None:
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    prescription = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        created_at=NOW,
        updated_at=NOW,
    )

    prescription.increment_progress(54, NOW)
    assert prescription.compliance_status is domain.ComplianceStatus.COMPLIED

    prescription.increment_progress(30, NOW)
    assert prescription.current_completed_minutes == 54

    prescription.record_outcome(status=domain.OutcomeStatus.IMPROVED, at=NOW)
    assert prescription.outcome_status is domain.OutcomeStatus.IMPROVED

    prescription.record_outcome(status=domain.OutcomeStatus.UNRESOLVED, at=NOW)
    assert prescription.outcome_status is domain.OutcomeStatus.IMPROVED


def test_apply_period_clinical_outcomes() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)
    assert pat.status is domain.PatternStatus.CONFIRMED

    # Baseline frozen at prescription creation: 6/30 = 0.20 poor time, 4/30 = 0.1333 forgotten
    p_time = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=6,
        baseline_error_rate=0.20,
        at=NOW,
    )

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.1333,
        at=NOW,
    )

    current_exam1_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 70.0,
            "total_questions": 30,
            "correct_count": 21,
            "wrong_count": 5,
            "unanswered_count": 4,
            "reasons_count": {
                "POOR_TIME_MANAGEMENT": 2,
                "FORGOTTEN": 1,
            },
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    current_exam2_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 75.0,
            "total_questions": 20,
            "correct_count": 15,
            "wrong_count": 3,
            "unanswered_count": 2,
            "reasons_count": {
                "POOR_TIME_MANAGEMENT": 1,
                "FORGOTTEN": 0,
            },
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    exam_date = date(2026, 11, 14)
    anchor_minutes_by_date: dict[date, dict[domain.CatalogId, int]] = {
        exam_date: {cat_id: 45}
    }

    p_time.increment_progress(30, NOW)

    updated = domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[
            (exam_date, current_exam1_subjects),
            (exam_date, current_exam2_subjects),
        ],
        anchor_review_minutes_by_date=anchor_minutes_by_date,
        evaluated_at=NOW,
    )

    assert updated is True
    assert p_time.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p_time.outcome_status is domain.OutcomeStatus.PARTIALLY_IMPROVED
    assert p_anchor.current_completed_minutes == 45
    assert p_anchor.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.PARTIALLY_IMPROVED
    assert pat.consecutive_clean_count == 0


def test_evaluate_period_clean_resolution() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_time = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.1333,
        at=NOW,
    )

    clean_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 90.0,
            "total_questions": 30,
            "correct_count": 27,
            "wrong_count": 3,
            "unanswered_count": 0,
            "reasons_count": {
                "POOR_TIME_MANAGEMENT": 0,
            },
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    exam_date = date(2026, 11, 14)
    empty_anchor: dict[date, dict[domain.CatalogId, int]] = {}

    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(exam_date, clean_subjects)],
        anchor_review_minutes_by_date=empty_anchor,
        evaluated_at=NOW,
    )
    # Zero logged minutes + 0 exam errors -> IGNORED / NOT_EVALUATED (no unearned cure),
    # while pattern clean-exam resolution still advances independently.
    assert p_time.compliance_status is domain.ComplianceStatus.IGNORED
    assert p_time.outcome_status is domain.OutcomeStatus.NOT_EVALUATED
    assert pat.consecutive_clean_count == 1
    assert pat.status is domain.PatternStatus.CONFIRMED

    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(exam_date, clean_subjects)],
        anchor_review_minutes_by_date=empty_anchor,
        evaluated_at=NOW,
    )
    resolved_pat = ledger.patterns[(domain.PatternType.SPEED_DEFICIT, cat_id)]
    assert resolved_pat.consecutive_clean_count == 2
    assert resolved_pat.status is domain.PatternStatus.RESOLVED


def test_evaluate_period_anchor_pre_exam_review_multi_exam_clamped_averaging() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=5,
        baseline_error_rate=0.25,
        at=NOW,
    )

    wed_date = date(2026, 11, 12)
    fri_date = date(2026, 11, 14)

    wed_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 70.0,
            "total_questions": 20,
            "correct_count": 14,
            "wrong_count": 4,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]
    fri_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 75.0,
            "total_questions": 20,
            "correct_count": 15,
            "wrong_count": 3,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        wed_date: {cat_id: 80},
        fri_date: {cat_id: 20},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (wed_date, wed_subjects),
        (fri_date, fri_subjects),
    ]

    updated = domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert updated is True
    assert p_anchor.current_completed_minutes == 40
    assert p_anchor.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.IMPROVED


def test_evaluate_period_anchor_pre_exam_review_compliance_gated_improvement() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    wed_date = date(2026, 11, 12)
    fri_date = date(2026, 11, 14)

    wed_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 80.0,
            "total_questions": 20,
            "correct_count": 16,
            "wrong_count": 2,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]
    fri_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 85.0,
            "total_questions": 20,
            "correct_count": 17,
            "wrong_count": 2,
            "unanswered_count": 1,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        wed_date: {cat_id: 70},
        fri_date: {cat_id: 60},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (wed_date, wed_subjects),
        (fri_date, fri_subjects),
    ]

    updated = domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert updated is True
    assert p_anchor.current_completed_minutes == 60
    assert p_anchor.compliance_status is domain.ComplianceStatus.COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.IMPROVED


def test_evaluate_period_anchor_pre_exam_review_non_compliance_unresolved_errors() -> (
    None
):
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    exam_date = date(2026, 11, 14)
    current_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 5},
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        exam_date: {cat_id: 10},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (exam_date, current_subjects),
    ]

    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert p_anchor.current_completed_minutes == 10
    assert p_anchor.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.UNRESOLVED


def test_evaluate_period_anchor_pre_exam_review_same_day_exams() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.15,
        at=NOW,
    )

    exam_date = date(2026, 11, 14)
    exam1_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 75.0,
            "total_questions": 20,
            "correct_count": 15,
            "wrong_count": 3,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]
    exam2_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 80.0,
            "total_questions": 20,
            "correct_count": 16,
            "wrong_count": 2,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        exam_date: {cat_id: 60},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (exam_date, exam1_subjects),
        (exam_date, exam2_subjects),
    ]

    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert p_anchor.current_completed_minutes == 60
    assert p_anchor.compliance_status is domain.ComplianceStatus.COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.IMPROVED


def test_record_anchor_progress_idempotent_high_water_mark_and_dormant_preservation() -> (
    None
):
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    p_anchor = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        activation_status=domain.PrescriptionActivationStatus.DORMANT_BACKLOG,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        created_at=NOW,
        updated_at=NOW,
    )

    # First call records 30m
    assert p_anchor.record_anchor_progress(30, NOW) is True
    assert p_anchor.current_completed_minutes == 30
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING

    # Repeated/retried call with 30m must NOT sum to 60m (idempotent high-water mark)
    assert p_anchor.record_anchor_progress(30, NOW) is False
    assert p_anchor.current_completed_minutes == 30
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING

    # Lower observation does not regress high-water mark; higher observation advances it
    assert p_anchor.record_anchor_progress(20, NOW) is False
    assert p_anchor.current_completed_minutes == 30
    assert p_anchor.record_anchor_progress(45, NOW) is True
    assert p_anchor.current_completed_minutes == 45

    # Reaching >= 90% marks COMPLIED without tagging activation_status as AWAITING_RETEST
    assert p_anchor.record_anchor_progress(54, NOW) is True
    assert p_anchor.current_completed_minutes == 54
    final_anchor_compliance: domain.ComplianceStatus = p_anchor.compliance_status
    assert final_anchor_compliance is domain.ComplianceStatus.COMPLIED
    assert (
        p_anchor.activation_status is domain.PrescriptionActivationStatus.DORMANT_BACKLOG
    )


def test_evaluate_period_anchor_unique_exam_date_deduplication() -> None:
    """Two exams on Friday must not double-weight Thursday's single 60m review against Wednesday."""
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    wed_date = date(2026, 11, 11)
    fri_date = date(2026, 11, 13)
    clean_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 85.0,
            "total_questions": 20,
            "correct_count": 17,
            "wrong_count": 2,
            "unanswered_count": 1,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]
    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        wed_date: {cat_id: 45},
        fri_date: {cat_id: 60},
    }

    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[
            (wed_date, clean_subjects),
            (fri_date, clean_subjects),
            (fri_date, clean_subjects),
        ],
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW + timedelta(days=20),
    )

    # Unique dates {Wed(45), Fri(60)} -> round(52.5) = 52 (< 54 -> PARTIALLY_COMPLIED),
    # NOT (45 + 60 + 60) / 3 = 55 (falsely COMPLIED).
    assert p_anchor.current_completed_minutes == 52
    assert p_anchor.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.IMPROVED


def test_evaluate_period_anchor_zero_minutes_improved_vs_unresolved() -> None:
    student_id = domain.UserId(uuid4())
    cat_improved = domain.CatalogId(uuid4())
    cat_unresolved = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat_imp = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_improved,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_improved,
        at=NOW,
    )
    p_imp = ledger.add_prescription(
        pattern_id=pat_imp.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_improved,
        target_minutes=45,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    pat_unres = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_unresolved,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_unresolved,
        at=NOW,
    )
    p_unres = ledger.add_prescription(
        pattern_id=pat_unres.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_unresolved,
        target_minutes=45,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    exam_date = date(2026, 11, 10)
    exam_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_improved),
            "score_percentage": 85.0,
            "total_questions": 20,
            "correct_count": 17,
            "wrong_count": 2,
            "unanswered_count": 1,
            "reasons_count": {"FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        },
        {
            "subject_id": str(cat_unresolved),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {"FORGOTTEN": 5},
            "tested_section_ids": [],
            "sections": [],
        },
    ]
    empty_anchor: dict[date, dict[domain.CatalogId, int]] = {}

    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(exam_date, exam_subjects)],
        anchor_review_minutes_by_date=empty_anchor,
        evaluated_at=NOW + timedelta(days=15),
    )

    # 0 min + improved -> (IGNORED, NOT_EVALUATED) (no unearned cure, no zombie)
    assert p_imp.compliance_status is domain.ComplianceStatus.IGNORED
    assert p_imp.outcome_status is domain.OutcomeStatus.NOT_EVALUATED

    # 0 min + persistent errors -> (IGNORED, UNRESOLVED) (preserves Continuity Lock & micro-dosing)
    assert p_unres.compliance_status is domain.ComplianceStatus.IGNORED
    assert p_unres.outcome_status is domain.OutcomeStatus.UNRESOLVED

    curr_stats = domain.aggregate_catalog_exam_stats([exam_subjects])
    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_improved: ("زیست‌شناسی", None),
        cat_unresolved: ("فیزیک", None),
    }
    follow_ups = domain.resolve_prescription_follow_ups(
        ledger, catalog_names=catalog_names, current_stats=curr_stats
    )
    assert follow_ups.milestone_sections == []
    assert cat_improved not in follow_ups.unresolved_locks
    assert cat_unresolved in follow_ups.unresolved_locks
    assert (
        follow_ups.unresolved_locks[cat_unresolved].follow_up.compliance_status
        is domain.ComplianceStatus.IGNORED
    )
    assert (
        follow_ups.unresolved_locks[cat_unresolved].follow_up.outcome_status
        is domain.OutcomeStatus.UNRESOLVED
    )


def test_evaluate_period_skips_pre_creation_exams_and_anchor_48h_grace() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    # Created on Tehran date 2026-10-27
    pat_speed = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    p_timed = ledger.add_prescription(
        pattern_id=pat_speed.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )
    p_timed.increment_progress(60, NOW)

    pat_decay = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    p_anchor = ledger.add_prescription(
        pattern_id=pat_decay.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=45,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )

    bad_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {"POOR_TIME_MANAGEMENT": 5, "FORGOTTEN": 5},
            "tested_section_ids": [],
            "sections": [],
        }
    ]
    clean_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 85.0,
            "total_questions": 20,
            "correct_count": 17,
            "wrong_count": 2,
            "unanswered_count": 1,
            "reasons_count": {"POOR_TIME_MANAGEMENT": 0, "FORGOTTEN": 0},
            "tested_section_ids": [],
            "sections": [],
        }
    ]

    # Oct 26 is BEFORE created_at (Oct 27); Oct 28 is only +1 day (< 2-day anchor grace window)
    empty_anchor: dict[date, dict[domain.CatalogId, int]] = {}
    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(date(2026, 10, 26), bad_subjects)],
        anchor_review_minutes_by_date=empty_anchor,
        evaluated_at=NOW + timedelta(days=1),
    )
    assert p_timed.outcome_status is domain.OutcomeStatus.PENDING
    assert p_anchor.outcome_status is domain.OutcomeStatus.PENDING

    # Oct 28 grades p_timed (>= Oct 27) while skipping p_anchor (< Oct 27 + 2 days = Oct 29)
    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(date(2026, 10, 28), clean_subjects)],
        anchor_review_minutes_by_date=empty_anchor,
        evaluated_at=NOW + timedelta(days=2),
    )
    timed_outcome_after: domain.OutcomeStatus = p_timed.outcome_status
    assert timed_outcome_after is domain.OutcomeStatus.IMPROVED
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING
    assert p_anchor.outcome_status is domain.OutcomeStatus.PENDING

    # Oct 29 satisfies full 48h grace window -> p_anchor now evaluates cleanly
    anchor_map: dict[date, dict[domain.CatalogId, int]] = {
        date(2026, 10, 29): {cat_id: 45}
    }
    domain.apply_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(date(2026, 10, 29), clean_subjects)],
        anchor_review_minutes_by_date=anchor_map,
        evaluated_at=NOW + timedelta(days=3),
    )
    anchor_compliance_after: domain.ComplianceStatus = p_anchor.compliance_status
    anchor_outcome_after: domain.OutcomeStatus = p_anchor.outcome_status
    assert anchor_compliance_after is domain.ComplianceStatus.COMPLIED
    assert anchor_outcome_after is domain.OutcomeStatus.IMPROVED


def test_resolve_prescription_follow_ups_skips_not_evaluated_without_shadowing() -> (
    None
):
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = _make_ledger(student_id)

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        at=NOW,
    )
    p_milestone = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=45,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW,
    )
    p_milestone.record_anchor_progress(45, NOW + timedelta(days=5))
    p_milestone.record_outcome(
        status=domain.OutcomeStatus.IMPROVED, at=NOW + timedelta(days=5)
    )

    # Newer cancelled prescription for same catalog has a later updated_at, but NOT_EVALUATED
    # must be skipped before seen_catalogs so it does not shadow the real milestone.
    p_cancelled = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        target_catalog_id=cat_id,
        target_minutes=90,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=4,
        baseline_error_rate=0.20,
        at=NOW + timedelta(days=6),
    )
    p_cancelled.cancel(NOW + timedelta(days=7))

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_id: ("زیست‌شناسی", None)
    }
    curr_stats: dict[domain.CatalogId, domain.AggregatedCatalogExamStats] = {
        cat_id: {
            "total_questions": 20,
            "poor_time_count": 0,
            "forgotten_count": 0,
            "poor_time_rate": 0.0,
            "forgotten_rate": 0.0,
        }
    }
    follow_ups = domain.resolve_prescription_follow_ups(
        ledger, catalog_names=catalog_names, current_stats=curr_stats
    )
    assert len(follow_ups.milestone_sections) == 1
    assert follow_ups.milestone_sections[0].catalog_id == cat_id
    assert follow_ups.unresolved_locks == {}
