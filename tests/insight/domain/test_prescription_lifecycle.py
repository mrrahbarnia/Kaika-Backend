"""Tests for StudentPrescription lifecycle, compliance tracking, and pattern resolution."""

from datetime import date, timedelta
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
            previous_error_count=7,
            current_error_count=0,
            current_error_rate=0.0,
        )
        is domain.OutcomeStatus.IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7,
            current_error_count=2,
            current_error_rate=0.10,
        )
        is domain.OutcomeStatus.PARTIALLY_IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=7,
            current_error_count=7,
            current_error_rate=0.35,
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            previous_error_count=None,
            current_error_count=3,
            current_error_rate=0.15,
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            current_error_count=2,
            current_error_rate=0.10,
            previous_error_rate=0.20,
        )
        is domain.OutcomeStatus.PARTIALLY_IMPROVED
    )
    assert (
        domain.classify_prescription_outcome(
            current_error_count=2,
            current_error_rate=0.15,
            previous_error_rate=0.10,
        )
        is domain.OutcomeStatus.UNRESOLVED
    )
    assert (
        domain.classify_prescription_outcome(
            current_error_count=0,
            current_error_rate=0.0,
            previous_error_rate=0.20,
        )
        is domain.OutcomeStatus.IMPROVED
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


def test_evaluate_period_clinical_outcomes() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
    )

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)
    assert pat.status is domain.PatternStatus.CONFIRMED

    p_time = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=NOW,
    )

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=NOW,
    )

    baseline_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 30,
            "correct_count": 15,
            "wrong_count": 10,
            "unanswered_count": 5,
            "reasons_count": {
                "POOR_TIME_MANAGEMENT": 6,
                "FORGOTTEN": 4,
            },
            "sections": [],
        }
    ]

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
            "sections": [],
        }
    ]

    # Baseline rate: 6/30 = 0.20 poor time, 4/30 = 0.1333 forgotten
    # Current period aggregated: 3/50 = 0.06 poor time, 1/50 = 0.02 forgotten
    exam_date = date(2026, 11, 14)
    anchor_minutes_by_date: dict[date, dict[domain.CatalogId, int]] = {
        exam_date: {cat_id: 45}
    }

    updated = domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[
            (exam_date, current_exam1_subjects),
            (exam_date, current_exam2_subjects),
        ],
        baseline_exams_subjects=[baseline_subjects],
        anchor_review_minutes_by_date=anchor_minutes_by_date,
        evaluated_at=NOW,
    )

    assert updated is True
    # Rate dropped from 0.20 to 0.06 -> PARTIALLY_IMPROVED
    assert p_time.outcome_status is domain.OutcomeStatus.PARTIALLY_IMPROVED
    # Anchor prescription got 45 minutes of progress
    assert p_anchor.current_completed_minutes == 45
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING
    assert p_anchor.outcome_status is domain.OutcomeStatus.PENDING
    # Since poor_time errors were > 0 (3 errors total), clean count was reset
    assert pat.consecutive_clean_count == 0


def test_evaluate_period_clean_resolution() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
    )

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_time = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=cat_id,
        target_minutes=60,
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
            "sections": [],
        }
    ]

    exam_date = date(2026, 11, 14)
    empty_anchor: dict[date, dict[domain.CatalogId, int]] = {}

    # Period 1: Clean (0 poor time errors)
    domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(exam_date, clean_subjects)],
        baseline_exams_subjects=[],
        anchor_review_minutes_by_date=empty_anchor,
        evaluated_at=NOW,
    )
    assert p_time.outcome_status is domain.OutcomeStatus.IMPROVED
    assert pat.consecutive_clean_count == 1
    assert pat.status is domain.PatternStatus.CONFIRMED

    # Period 2: Clean again (0 poor time errors) -> 2 clean periods resolves pattern!
    domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=[(exam_date, clean_subjects)],
        baseline_exams_subjects=[],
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
    ledger = domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
    )

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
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
            "reasons_count": {
                "FORGOTTEN": 0,
            },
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
            "reasons_count": {
                "FORGOTTEN": 0,
            },
            "sections": [],
        }
    ]

    baseline_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {
                "FORGOTTEN": 5,
            },
            "sections": [],
        }
    ]

    # Student did 80m before Wed (clamped to 60) and 20m before Fri (clamped to 20).
    # Clamped average = (60 + 20) / 2 = 40 minutes.
    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        wed_date: {cat_id: 80},
        fri_date: {cat_id: 20},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (wed_date, wed_subjects),
        (fri_date, fri_subjects),
    ]

    updated = domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        baseline_exams_subjects=[baseline_subjects],
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert updated is True
    # Clamped average of (min(80, 60) + min(20, 60)) / 2 = (60 + 20) / 2 = 40 mins
    assert p_anchor.current_completed_minutes == 40
    # Under target 60 -> PENDING compliance
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING
    # Even though forgotten errors dropped to 0, outcome is NOT IMPROVED because student did not comply
    assert p_anchor.outcome_status is domain.OutcomeStatus.PENDING


def test_evaluate_period_anchor_pre_exam_review_compliance_gated_improvement() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
    )

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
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
            "reasons_count": {
                "FORGOTTEN": 0,
            },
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
            "reasons_count": {
                "FORGOTTEN": 0,
            },
            "sections": [],
        }
    ]

    baseline_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {
                "FORGOTTEN": 4,
            },
            "sections": [],
        }
    ]

    # Student achieved 60m+ before Wed and 60m+ before Fri
    # Clamped average = (60 + 60) / 2 = 60 minutes.
    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        wed_date: {cat_id: 70},
        fri_date: {cat_id: 60},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (wed_date, wed_subjects),
        (fri_date, fri_subjects),
    ]

    updated = domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        baseline_exams_subjects=[baseline_subjects],
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert updated is True
    assert p_anchor.current_completed_minutes == 60
    assert p_anchor.compliance_status is domain.ComplianceStatus.COMPLIED
    # Because student complied AND forgotten errors reached 0 -> IMPROVED!
    assert p_anchor.outcome_status is domain.OutcomeStatus.IMPROVED


def test_evaluate_period_anchor_pre_exam_review_non_compliance_unresolved_errors() -> (
    None
):
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
    )

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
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
            "reasons_count": {
                "FORGOTTEN": 5,
            },
            "sections": [],
        }
    ]

    baseline_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {
                "FORGOTTEN": 4,
            },
            "sections": [],
        }
    ]

    # Student did only 10m review
    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        exam_date: {cat_id: 10},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (exam_date, current_subjects),
    ]

    domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        baseline_exams_subjects=[baseline_subjects],
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    assert p_anchor.current_completed_minutes == 10
    assert p_anchor.compliance_status is domain.ComplianceStatus.PENDING
    # Student failed to comply AND forgotten error rate worsened (5/20 vs 4/20) -> UNRESOLVED
    assert p_anchor.outcome_status is domain.OutcomeStatus.UNRESOLVED


def test_evaluate_period_anchor_pre_exam_review_same_day_exams() -> None:
    student_id = domain.UserId(uuid4())
    cat_id = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())
    ledger = domain.StudentHabitLedger(
        id=domain.StudentHabitLedgerId(uuid4()),
        student_id=student_id,
    )

    pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
        catalog_id=cat_id,
        at=NOW,
    )
    pat.register_occurrence(NOW)

    p_anchor = ledger.add_prescription(
        pattern_id=pat.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
        target_catalog_id=cat_id,
        target_minutes=60,
        at=NOW,
    )

    exam_date = date(2026, 11, 14)
    # Two exams on the same day (e.g. morning and afternoon)
    exam1_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 75.0,
            "total_questions": 20,
            "correct_count": 15,
            "wrong_count": 3,
            "unanswered_count": 2,
            "reasons_count": {
                "FORGOTTEN": 0,
            },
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
            "reasons_count": {
                "FORGOTTEN": 0,
            },
            "sections": [],
        }
    ]

    baseline_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(cat_id),
            "score_percentage": 50.0,
            "total_questions": 20,
            "correct_count": 10,
            "wrong_count": 8,
            "unanswered_count": 2,
            "reasons_count": {
                "FORGOTTEN": 3,
            },
            "sections": [],
        }
    ]

    # Pre-exam review for that day: 60 minutes
    anchor_by_date: dict[date, dict[domain.CatalogId, int]] = {
        exam_date: {cat_id: 60},
    }

    current_exams: list[tuple[date, list[domain.CompletedExamSubjectDict]]] = [
        (exam_date, exam1_subjects),
        (exam_date, exam2_subjects),
    ]

    domain.evaluate_period_clinical_outcomes(
        ledger=ledger,
        current_exams=current_exams,
        baseline_exams_subjects=[baseline_subjects],
        anchor_review_minutes_by_date=anchor_by_date,
        evaluated_at=NOW,
    )

    # Both exams occurred on the same date, so both look up exam_date -> [min(60, 60), min(60, 60)] -> average = 60
    assert p_anchor.current_completed_minutes == 60
    assert p_anchor.compliance_status is domain.ComplianceStatus.COMPLIED
    assert p_anchor.outcome_status is domain.OutcomeStatus.IMPROVED
