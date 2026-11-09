"""Tests for StudentPrescription lifecycle, compliance tracking, and pattern resolution."""

from datetime import timedelta
from uuid import uuid4

import pytest

from src.modules.insight import domain

from .support import NOW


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


def test_pattern_clean_exam_streak_reset() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)
    cat_id = domain.CatalogId(uuid4())

    p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    # Clean exam 1
    ledger.record_clean_exam(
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
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    cat_id = domain.CatalogId(uuid4())

    # Create pattern and escalate to CONFIRMED
    p = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    p.register_occurrence(NOW)
    assert p.occurrences_count == 2

    # Two clean exams resolve it
    ledger.record_clean_exam(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    ledger.record_clean_exam(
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
    relapsed_p.record_clean_exam(NOW)
    relapsed_p.record_clean_exam(NOW)
    status_after_clean: domain.PatternStatus = relapsed_p.status
    assert status_after_clean is domain.PatternStatus.RESOLVED

    relapsed_p.register_occurrence(NOW)
    status_after_reactivate: domain.PatternStatus = relapsed_p.status
    assert status_after_reactivate is domain.PatternStatus.CONFIRMED
    assert relapsed_p.occurrences_count == 4
    assert relapsed_p.resolved_at is None


def test_prescription_compliance_progress() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)

    cat_id = domain.CatalogId(uuid4())
    pattern_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    prescription: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pattern_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=90,
        at=NOW,
    )

    assert prescription.target_minutes == 90
    assert prescription.current_completed_minutes == 0

    # Step 1: 45 minutes completed
    ledger.increment_prescription_progress(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        minutes=45,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 45

    # Step 2: another 45 minutes -> 90 reached -> COMPLIED!
    ledger.increment_prescription_progress(
        target_catalog_id=cat_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        minutes=45,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 90
    assert prescription.compliance_status is domain.ComplianceStatus.COMPLIED


def test_prescription_lifecycle_domain_transitions() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    # Case 1: Evaluate compliance with 0 minutes -> IGNORED
    p1 = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        student_id=student_id,
        pattern_id=pat_id,
        report_id=report_id,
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
        report_id=report_id,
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
        report_id=report_id,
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


def test_resolve_prescription_remedy_mappings() -> None:
    # 1. Timed questions -> ADD_TIMED_TESTS
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.TIMED,
        )
        is domain.PrescriptionType.ADD_TIMED_TESTS
    )

    # 2. Educational questions -> STRENGTHEN_FOUNDATIONAL_PRACTICE
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
        )
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )

    # 3. Practice questions -> STRENGTHEN_FOUNDATIONAL_PRACTICE
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.PRACTICE,
        )
        is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
    )

    # 4. Exam questions -> None
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=domain.TelemetryQuestionMode.EXAM,
        )
        is None
    )

    # 5. Questions with no mode -> None
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.QUESTIONS,
            question_mode=None,
        )
        is None
    )

    # 6. Review -> INCREASE_REVIEW_DOSAGE
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.REVIEW,
            question_mode=None,
        )
        is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
    )

    # 7. Study / Video -> None
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.STUDY,
            question_mode=None,
        )
        is None
    )
    assert (
        domain.resolve_prescription_remedy(
            block_kind=domain.TelemetryBlockKind.VIDEO,
            question_mode=None,
        )
        is None
    )


def test_strengthen_foundational_practice_compliance_progress() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    prescription: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE,
        target_catalog_id=cat_id,
        target_minutes=90,
        at=NOW,
    )

    # Resolving educational block credits STRENGTHEN_FOUNDATIONAL_PRACTICE
    remedy = domain.resolve_prescription_remedy(
        block_kind=domain.TelemetryBlockKind.QUESTIONS,
        question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
    )
    assert remedy is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE

    # Step 1: 50 minutes completed
    ledger.increment_prescription_progress(
        target_catalog_id=cat_id,
        prescription_type=remedy,
        minutes=50,
        at=NOW,
    )
    assert prescription.current_completed_minutes == 50

    # Step 2: another 35 minutes -> 85 minutes (>= 81 mins [90% of 90]) -> COMPLIED!
    ledger.increment_prescription_progress(
        target_catalog_id=cat_id,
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
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    created_at = NOW - timedelta(days=16)

    # Standard prescription issued 16 days ago
    p_timed: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=created_at,
    )

    # Event-anchored prescription issued 16 days ago
    p_anchor: domain.StudentPrescription = ledger.add_prescription(
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=created_at,
    )

    # Cycle 2 closes (14-day cutoff)
    cutoff_at = NOW - timedelta(days=2)

    expired = ledger.close_expired_prescriptions_before(
        cutoff_at=cutoff_at,
    )

    # Standard prescription expires at 14-day cutoff
    assert p_timed in expired
    assert p_timed.compliance_status is domain.ComplianceStatus.IGNORED

    # ANCHOR_PRE_EXAM_REVIEW survives the 14-day cutoff and remains PENDING
    assert p_anchor not in expired
    status_pending: domain.ComplianceStatus = p_anchor.compliance_status
    assert status_pending is domain.ComplianceStatus.PENDING

    # Cycle 3 closes (past the 30-day / 2-cycle horizon)
    final_cutoff = NOW + timedelta(days=15)
    expired_final = ledger.close_expired_prescriptions_before(
        cutoff_at=final_cutoff,
    )

    # Now past 30 days without an exam -> expires to IGNORED
    assert p_anchor in expired_final
    status_ignored: domain.ComplianceStatus = p_anchor.compliance_status
    assert status_ignored is domain.ComplianceStatus.IGNORED


def test_therapeutic_dosage_90_percent_boundary_conditions() -> None:
    # Target = 60 minutes
    # 53 min: 53 * 10 = 530 < 540 -> not complied (88.3%)
    assert not domain.is_prescription_complied(completed_minutes=53, target_minutes=60)
    assert (
        domain.classify_prescription_compliance(completed_minutes=53, target_minutes=60)
        is domain.ComplianceStatus.PARTIALLY_COMPLIED
    )

    # 54 min: 54 * 10 = 540 >= 540 -> exactly 90.0% -> complied
    assert domain.is_prescription_complied(completed_minutes=54, target_minutes=60)
    assert (
        domain.classify_prescription_compliance(completed_minutes=54, target_minutes=60)
        is domain.ComplianceStatus.COMPLIED
    )

    # Target = 45 minutes
    # 40 min: 400 < 405 -> PARTIALLY_COMPLIED (88.9%)
    assert not domain.is_prescription_complied(completed_minutes=40, target_minutes=45)
    assert (
        domain.classify_prescription_compliance(completed_minutes=40, target_minutes=45)
        is domain.ComplianceStatus.PARTIALLY_COMPLIED
    )

    # 41 min: 410 >= 405 -> COMPLIED (91.1%)
    assert domain.is_prescription_complied(completed_minutes=41, target_minutes=45)
    assert (
        domain.classify_prescription_compliance(completed_minutes=41, target_minutes=45)
        is domain.ComplianceStatus.COMPLIED
    )

    # 0 min: IGNORED
    assert (
        domain.classify_prescription_compliance(completed_minutes=0, target_minutes=60)
        is domain.ComplianceStatus.IGNORED
    )


def test_prescription_target_minutes_validation() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    with pytest.raises(domain.InvalidPrescriptionTargetError):
        domain.StudentPrescription(
            id=domain.PrescriptionId(uuid4()),
            student_id=student_id,
            pattern_id=pat_id,
            report_id=report_id,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            target_catalog_id=cat_id,
            target_minutes=0,
            current_completed_minutes=0,
            compliance_status=domain.ComplianceStatus.PENDING,
            outcome_status=domain.OutcomeStatus.PENDING,
            created_at=NOW,
            updated_at=NOW,
        )

    with pytest.raises(domain.InvalidPrescriptionTargetError):
        domain.StudentPrescription(
            id=domain.PrescriptionId(uuid4()),
            student_id=student_id,
            pattern_id=pat_id,
            report_id=report_id,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            target_catalog_id=cat_id,
            target_minutes=-15,
            current_completed_minutes=0,
            compliance_status=domain.ComplianceStatus.PENDING,
            outcome_status=domain.OutcomeStatus.PENDING,
            created_at=NOW,
            updated_at=NOW,
        )


def test_supersede_pending_prescriptions_for_pattern() -> None:
    student_id = domain.UserId(uuid4())
    ledger_id = domain.StudentHabitLedgerId(uuid4())
    ledger = domain.StudentHabitLedger(id=ledger_id, student_id=student_id)
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    # Add active prescription 1 with partial progress (30 / 60 min)
    p1 = ledger.add_prescription(
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=NOW,
    )
    p1.increment_progress(30, NOW)

    # Add another prescription for a DIFFERENT pattern
    diff_pat_id = domain.PatternTrackerId(uuid4())
    p2 = ledger.add_prescription(
        pattern_id=diff_pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.INCREASE_REVIEW_DOSAGE,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=NOW,
    )

    # Supersede pending prescriptions for pat_id
    superseded = ledger.supersede_pending_prescriptions_for_pattern(pat_id, at=NOW)
    assert superseded == [p1]
    assert p1.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p1.evaluated_at == NOW

    # p2 was for a different pattern, so it remains PENDING
    assert p2.compliance_status is domain.ComplianceStatus.PENDING


def test_prescription_progress_lock_once_complied_or_ignored() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    pat_id = domain.PatternTrackerId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    prescription = domain.StudentPrescription(
        id=domain.PrescriptionId(uuid4()),
        student_id=student_id,
        pattern_id=pat_id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        current_completed_minutes=0,
        compliance_status=domain.ComplianceStatus.PENDING,
        outcome_status=domain.OutcomeStatus.PENDING,
        created_at=NOW,
        updated_at=NOW,
    )

    # Reach 54 minutes -> COMPLIED
    prescription.increment_progress(54, NOW)
    assert prescription.compliance_status is domain.ComplianceStatus.COMPLIED

    # Subsequent progress calls must be ignored (lock)
    prescription.increment_progress(30, NOW)
    assert prescription.current_completed_minutes == 54

    # Outcome evaluation lock: once outcome is set, cannot be overwritten
    prescription.evaluate_outcome(status=domain.OutcomeStatus.IMPROVED, at=NOW)
    assert prescription.outcome_status is domain.OutcomeStatus.IMPROVED

    prescription.evaluate_outcome(status=domain.OutcomeStatus.UNRESOLVED, at=NOW)
    assert prescription.outcome_status is domain.OutcomeStatus.IMPROVED
