from datetime import datetime, timedelta

from uuid6 import uuid7

from src.shared.const import AggregateRoot

from . import errors, types

# Event-anchored prescriptions (ANCHOR_PRE_EXAM_REVIEW) use a fixed 30-day calendar
# horizon independent of admin-triggered report period lengths (e.g., 4-day vs 14-day runs)
# so untested prescriptions survive exam calendar gaps without expiring prematurely.
ANCHOR_PRE_EXAM_REVIEW_MAX_AGE = timedelta(days=30)


class StudentPattern:
    id: types.PatternTrackerId
    student_id: types.UserId
    pattern_type: types.PatternType
    catalog_id: types.CatalogId
    catalog_scope: types.CatalogScope
    subject_id: types.CatalogId
    status: types.PatternStatus
    occurrences_count: int
    consecutive_clean_count: int
    first_detected_at: datetime
    last_detected_at: datetime
    resolved_at: datetime | None

    def __init__(
        self,
        *,
        id: types.PatternTrackerId,
        student_id: types.UserId,
        pattern_type: types.PatternType,
        catalog_id: types.CatalogId,
        catalog_scope: types.CatalogScope,
        subject_id: types.CatalogId,
        status: types.PatternStatus,
        occurrences_count: int,
        consecutive_clean_count: int,
        first_detected_at: datetime,
        last_detected_at: datetime,
        resolved_at: datetime | None = None,
    ) -> None:
        if catalog_scope is types.CatalogScope.SUBJECT and subject_id != catalog_id:
            raise errors.InvalidPatternScopeSubjectError()
        if catalog_scope is types.CatalogScope.SECTION and subject_id == catalog_id:
            raise errors.InvalidPatternScopeSubjectError()

        self.id = id
        self.student_id = student_id
        self.pattern_type = pattern_type
        self.catalog_id = catalog_id
        self.catalog_scope = catalog_scope
        self.subject_id = subject_id
        self.status = status
        self.occurrences_count = occurrences_count
        self.consecutive_clean_count = consecutive_clean_count
        self.first_detected_at = first_detected_at
        self.last_detected_at = last_detected_at
        self.resolved_at = resolved_at

    def register_occurrence(self, at: datetime) -> None:
        self.occurrences_count += 1
        self.consecutive_clean_count = 0
        self.last_detected_at = at

        if self.status is types.PatternStatus.RESOLVED:
            self.status = types.PatternStatus.CONFIRMED
            self.resolved_at = None
        elif (
            self.status is types.PatternStatus.EMERGING and self.occurrences_count >= 2
        ):
            self.status = types.PatternStatus.CONFIRMED

    def record_clean_period(self, at: datetime) -> bool:
        if self.status is types.PatternStatus.RESOLVED:
            return False

        self.consecutive_clean_count += 1
        # 2 consecutive clean periods resolve the pattern
        if self.consecutive_clean_count >= 2:
            self.status = types.PatternStatus.RESOLVED
            self.resolved_at = at
            return True

        return False

    def reset_clean_count(self) -> bool:
        if self.consecutive_clean_count > 0:
            self.consecutive_clean_count = 0
            return True

        return False


class StudentPrescription:
    id: types.PrescriptionId
    pattern_id: types.PatternTrackerId
    report_id: types.InsightReportId
    prescription_type: types.PrescriptionType
    target_catalog_id: types.CatalogId
    target_minutes: int
    current_completed_minutes: int
    compliance_status: types.ComplianceStatus
    outcome_status: types.OutcomeStatus
    activation_status: types.PrescriptionActivationStatus
    baseline_error_count: int
    baseline_error_rate: float
    created_at: datetime
    updated_at: datetime
    evaluated_at: datetime | None

    def __init__(
        self,
        *,
        id: types.PrescriptionId,
        pattern_id: types.PatternTrackerId,
        report_id: types.InsightReportId,
        prescription_type: types.PrescriptionType,
        target_catalog_id: types.CatalogId,
        target_minutes: int,
        current_completed_minutes: int,
        compliance_status: types.ComplianceStatus,
        outcome_status: types.OutcomeStatus,
        activation_status: types.PrescriptionActivationStatus,
        baseline_error_count: int,
        baseline_error_rate: float,
        created_at: datetime,
        updated_at: datetime,
        evaluated_at: datetime | None = None,
    ) -> None:
        if target_minutes <= 0:
            raise errors.InvalidPrescriptionTargetError()

        self.id = id
        self.pattern_id = pattern_id
        self.report_id = report_id
        self.prescription_type = prescription_type
        self.target_catalog_id = target_catalog_id
        self.target_minutes = target_minutes
        self.current_completed_minutes = current_completed_minutes
        self.compliance_status = compliance_status
        self.outcome_status = outcome_status
        self.activation_status = activation_status
        self.baseline_error_count = max(0, baseline_error_count)
        self.baseline_error_rate = max(0.0, min(1.0, baseline_error_rate))
        self.created_at = created_at
        self.updated_at = updated_at
        self.evaluated_at = evaluated_at

    def increment_progress(self, minutes: int, at: datetime) -> None:
        if self.compliance_status is not types.ComplianceStatus.PENDING:
            return

        self.current_completed_minutes += minutes
        self.updated_at = at

        if is_prescription_complied(
            completed_minutes=self.current_completed_minutes,
            target_minutes=self.target_minutes,
        ):
            self.compliance_status = types.ComplianceStatus.COMPLIED
            self.evaluated_at = at
            if (
                self.activation_status
                is types.PrescriptionActivationStatus.DORMANT_BACKLOG
            ):
                self.activation_status = (
                    types.PrescriptionActivationStatus.AWAITING_RETEST
                )

    def record_anchor_progress(self, minutes: int, at: datetime) -> bool:
        """
        Idempotently records representative per-exam 48h review minutes (high-water mark).

        Unlike `increment_progress` (which sums individual study sessions), anchor progress is
        derived from period exam windows. Taking `max(...)` prevents worker retries or repeated
        evaluations from double-counting the same exam window, and leaves `activation_status`
        unchanged because outcome grading runs immediately after on the same retest exam.
        """
        if self.compliance_status is not types.ComplianceStatus.PENDING:
            return False

        if minutes <= 0:
            return False

        new_completed = max(self.current_completed_minutes, minutes)
        reached_compliance = is_prescription_complied(
            completed_minutes=new_completed,
            target_minutes=self.target_minutes,
        )
        if new_completed == self.current_completed_minutes and not reached_compliance:
            return False

        self.current_completed_minutes = new_completed
        self.updated_at = at

        if reached_compliance:
            self.compliance_status = types.ComplianceStatus.COMPLIED
            self.evaluated_at = at

        return True

    def evaluate_compliance(self, at: datetime) -> None:
        if self.compliance_status is not types.ComplianceStatus.PENDING:
            return

        self.evaluated_at = at
        self.updated_at = at
        self.compliance_status = classify_prescription_compliance(
            completed_minutes=self.current_completed_minutes,
            target_minutes=self.target_minutes,
        )

    def record_outcome(
        self,
        *,
        status: types.OutcomeStatus,
        at: datetime,
    ) -> None:
        if self.outcome_status is not types.OutcomeStatus.PENDING:
            return

        self.outcome_status = status
        self.evaluated_at = at
        self.updated_at = at

    def activate_from_backlog(self, at: datetime) -> None:
        if self.activation_status is types.PrescriptionActivationStatus.DORMANT_BACKLOG:
            self.activation_status = types.PrescriptionActivationStatus.ACTIVE
            self.updated_at = at

    def defer_untested(self, at: datetime) -> None:
        if self.activation_status is not types.PrescriptionActivationStatus.ACTIVE:
            return
        if self.current_completed_minutes > 0:
            self.activation_status = types.PrescriptionActivationStatus.AWAITING_RETEST
        else:
            self.activation_status = types.PrescriptionActivationStatus.DORMANT_BACKLOG
        self.updated_at = at

    def cancel(self, at: datetime) -> None:
        """Cancels a prescription across both compliance and outcome so it never leaks into later cycles."""
        changed = False
        if self.compliance_status is types.ComplianceStatus.PENDING:
            self.compliance_status = types.ComplianceStatus.IGNORED
            changed = True
        if self.outcome_status is types.OutcomeStatus.PENDING:
            self.outcome_status = types.OutcomeStatus.NOT_EVALUATED
            changed = True
        if changed:
            self.evaluated_at = at
            self.updated_at = at


class StudentHabitLedger(AggregateRoot):
    def __init__(
        self,
        *,
        id: types.StudentHabitLedgerId,
        student_id: types.UserId,
        patterns: dict[tuple[types.PatternType, types.CatalogId], StudentPattern],
        prescriptions: list[StudentPrescription],
    ) -> None:
        super().__init__()
        self.id = id
        self.student_id = student_id
        self._patterns = patterns
        self._prescriptions = prescriptions

    @property
    def patterns(
        self,
    ) -> dict[tuple[types.PatternType, types.CatalogId], StudentPattern]:
        return self._patterns

    @property
    def prescriptions(self) -> list[StudentPrescription]:
        return self._prescriptions

    def pattern_by_id(
        self, pattern_id: types.PatternTrackerId
    ) -> StudentPattern | None:
        for pat in self._patterns.values():
            if pat.id == pattern_id:
                return pat
        return None

    def register_pattern_occurrence(
        self,
        *,
        pattern_type: types.PatternType,
        catalog_id: types.CatalogId,
        catalog_scope: types.CatalogScope,
        subject_id: types.CatalogId,
        at: datetime,
    ) -> StudentPattern:
        key = (pattern_type, catalog_id)
        existing = self._patterns.get(key)
        if existing is not None:
            existing.register_occurrence(at)
            return existing

        pattern = StudentPattern(
            id=types.PatternTrackerId(uuid7()),
            student_id=self.student_id,
            pattern_type=pattern_type,
            catalog_id=catalog_id,
            catalog_scope=catalog_scope,
            subject_id=subject_id,
            status=types.PatternStatus.EMERGING,
            occurrences_count=1,
            consecutive_clean_count=0,
            first_detected_at=at,
            last_detected_at=at,
        )
        self._patterns[key] = pattern

        return pattern

    def record_clean_period(
        self,
        *,
        pattern_type: types.PatternType,
        catalog_id: types.CatalogId,
        at: datetime,
    ) -> bool:
        key = (pattern_type, catalog_id)
        existing = self._patterns.get(key)
        if existing is not None:
            return existing.record_clean_period(at)

        return False

    def reset_clean_count(
        self,
        *,
        pattern_type: types.PatternType,
        catalog_id: types.CatalogId,
    ) -> bool:
        key = (pattern_type, catalog_id)
        existing = self._patterns.get(key)
        if existing is not None:
            return existing.reset_clean_count()

        return False

    def add_prescription(
        self,
        *,
        pattern_id: types.PatternTrackerId,
        report_id: types.InsightReportId,
        prescription_type: types.PrescriptionType,
        target_catalog_id: types.CatalogId,
        target_minutes: int,
        activation_status: types.PrescriptionActivationStatus,
        baseline_error_count: int,
        baseline_error_rate: float,
        at: datetime,
        id: types.PrescriptionId | None = None,
    ) -> StudentPrescription:
        prescription = StudentPrescription(
            id=id if id is not None else types.PrescriptionId(uuid7()),
            pattern_id=pattern_id,
            report_id=report_id,
            prescription_type=prescription_type,
            target_catalog_id=target_catalog_id,
            target_minutes=target_minutes,
            current_completed_minutes=0,
            compliance_status=types.ComplianceStatus.PENDING,
            outcome_status=types.OutcomeStatus.PENDING,
            activation_status=activation_status,
            baseline_error_count=baseline_error_count,
            baseline_error_rate=baseline_error_rate,
            created_at=at,
            updated_at=at,
        )
        self._prescriptions.append(prescription)

        return prescription

    def increment_prescription_progress(
        self,
        *,
        target_catalog_ids: frozenset[types.CatalogId],
        prescription_type: types.PrescriptionType,
        minutes: int,
        at: datetime,
    ) -> bool:
        """Applies shared compliance credit to all matching PENDING prescriptions across target catalogs."""
        updated = False
        for p in self._prescriptions:
            if (
                p.target_catalog_id in target_catalog_ids
                and p.prescription_type is prescription_type
                and p.compliance_status is types.ComplianceStatus.PENDING
            ):
                p.increment_progress(minutes, at)
                updated = True

        return updated

    def wake_up_backlog_prescription(
        self,
        *,
        prescription_id: types.PrescriptionId,
        at: datetime,
    ) -> bool:
        for p in self._prescriptions:
            if (
                p.id == prescription_id
                and p.activation_status
                is types.PrescriptionActivationStatus.DORMANT_BACKLOG
            ):
                p.activate_from_backlog(at)
                return True
        return False

    def close_expired_prescriptions_before(
        self,
        cutoff_at: datetime,
        *,
        evaluated_at: datetime,
        tested_catalog_ids: frozenset[types.CatalogId],
    ) -> list[StudentPrescription]:
        """Finalizes or defers older PENDING-compliance prescriptions at cycle close.

        - Non-anchor SUBJECT prescriptions expire when created before `cutoff_at`.
        - Untested ANCHOR_PRE_EXAM_REVIEW prescriptions expire only after a fixed 30-day
          calendar horizon from `evaluated_at` (`ANCHOR_PRE_EXAM_REVIEW_MAX_AGE`), keeping
          them alive across short admin-triggered periods (e.g., 4-day runs) when no exam
          has tested that subject yet.
        - Untested expired SUBJECT prescriptions that finalize to IGNORED also close
          `outcome_status = NOT_EVALUATED` so zero-effort expired rows never linger as zombies.
        - SECTION prescriptions that were tested finalize compliance; untested ACTIVE ones
          defer to AWAITING_RETEST/DORMANT_BACKLOG until a future exam tests that section.
        """
        changed: list[StudentPrescription] = []
        anchor_cutoff = evaluated_at - ANCHOR_PRE_EXAM_REVIEW_MAX_AGE
        patterns_by_id: dict[types.PatternTrackerId, StudentPattern] = {
            pat.id: pat for pat in self._patterns.values()
        }

        for p in self._prescriptions:
            if p.compliance_status is not types.ComplianceStatus.PENDING:
                continue

            is_anchor = (
                p.prescription_type is types.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
            )
            effective_cutoff = anchor_cutoff if is_anchor else cutoff_at
            if p.created_at >= effective_cutoff:
                continue

            stamp_at = evaluated_at if is_anchor else cutoff_at

            pat = patterns_by_id.get(p.pattern_id)
            is_section_scope = (
                pat is not None and pat.catalog_scope is types.CatalogScope.SECTION
            )
            if is_section_scope:
                if p.target_catalog_id in tested_catalog_ids:
                    p.evaluate_compliance(stamp_at)
                    changed.append(p)
                elif p.activation_status is types.PrescriptionActivationStatus.ACTIVE:
                    p.defer_untested(cutoff_at)
                    changed.append(p)
                continue

            p.evaluate_compliance(stamp_at)
            final_compliance: types.ComplianceStatus = p.compliance_status
            if (
                final_compliance is types.ComplianceStatus.IGNORED
                and p.target_catalog_id not in tested_catalog_ids
                and p.outcome_status is types.OutcomeStatus.PENDING
            ):
                p.record_outcome(
                    status=types.OutcomeStatus.NOT_EVALUATED, at=stamp_at
                )
            changed.append(p)

        return changed

    def supersede_pending_prescriptions_for_pattern(
        self,
        pattern_id: types.PatternTrackerId,
        at: datetime,
    ) -> list[StudentPrescription]:
        """Closes any pending compliance or outcome on older prescriptions being replaced."""
        superseded: list[StudentPrescription] = []
        for p in self._prescriptions:
            if p.pattern_id != pattern_id:
                continue
            if (
                p.compliance_status is not types.ComplianceStatus.PENDING
                and p.outcome_status is not types.OutcomeStatus.PENDING
            ):
                continue

            if p.compliance_status is types.ComplianceStatus.PENDING:
                p.evaluate_compliance(at)
            if p.outcome_status is types.OutcomeStatus.PENDING:
                p.record_outcome(status=types.OutcomeStatus.NOT_EVALUATED, at=at)
            superseded.append(p)

        return superseded


def is_prescription_complied(
    *,
    completed_minutes: int,
    target_minutes: int,
) -> bool:
    if target_minutes <= 0:
        return True

    return completed_minutes * 10 >= target_minutes * 9


def classify_prescription_compliance(
    *,
    completed_minutes: int,
    target_minutes: int,
) -> types.ComplianceStatus:
    if completed_minutes <= 0:
        return types.ComplianceStatus.IGNORED

    if is_prescription_complied(
        completed_minutes=completed_minutes,
        target_minutes=target_minutes,
    ):
        return types.ComplianceStatus.COMPLIED

    return types.ComplianceStatus.PARTIALLY_COMPLIED


def classify_prescription_outcome(
    *,
    current_error_count: int,
    current_error_rate: float,
    previous_error_count: int,
    previous_error_rate: float,
) -> types.OutcomeStatus:
    if current_error_count == 0 or current_error_rate == 0.0:
        return types.OutcomeStatus.IMPROVED

    if current_error_rate < previous_error_rate:
        return types.OutcomeStatus.PARTIALLY_IMPROVED

    if previous_error_rate == 0.0 and current_error_count < previous_error_count:
        return types.OutcomeStatus.PARTIALLY_IMPROVED

    return types.OutcomeStatus.UNRESOLVED
