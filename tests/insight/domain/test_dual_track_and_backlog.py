"""Domain tests for Slice 4 Dual-Track (SUBJECT + SECTION), Maze/Ghalamchi divergence,
Proactive Backlog Wake-Up, Top-2 active cap, Shared Compliance Credit, and deferred retest verification.
"""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from src.modules.insight import domain

from .support import NOW


def _empty_ledger(student_id: domain.UserId) -> domain.StudentHabitLedger:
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


def test_rollup_telemetry_to_subjects_and_anchor_review_without_double_counting() -> None:
    subj_physics = domain.CatalogId(uuid4())
    sec_1 = domain.CatalogId(uuid4())
    sec_2 = domain.CatalogId(uuid4())
    d1 = date(2026, 10, 10)
    d2 = date(2026, 10, 11)

    habits: list[domain.HabitTelemetrySnapshot] = [
        domain.HabitTelemetrySnapshot(
            catalog_id=sec_1,
            planned_minutes=60,
            actual_minutes=50,
            study_minutes=20,
            review_minutes=15,
            video_minutes=0,
            timed_question_minutes=15,
            practice_question_minutes=0,
            question_blocks_executed_count=1,
            daily_review_minutes={d1: 15},
            daily_study_minutes={d1: 50},
        ),
        domain.HabitTelemetrySnapshot(
            catalog_id=sec_2,
            planned_minutes=60,
            actual_minutes=40,
            study_minutes=10,
            review_minutes=10,
            video_minutes=0,
            timed_question_minutes=20,
            practice_question_minutes=0,
            question_blocks_executed_count=2,
            daily_review_minutes={d1: 5, d2: 5},
            daily_study_minutes={d1: 20, d2: 20},
        ),
        # Direct SUBJECT row must be summed once, never double-counted
        domain.HabitTelemetrySnapshot(
            catalog_id=subj_physics,
            planned_minutes=30,
            actual_minutes=30,
            study_minutes=30,
            review_minutes=0,
            video_minutes=0,
            timed_question_minutes=0,
            practice_question_minutes=0,
            question_blocks_executed_count=0,
            daily_review_minutes={},
            daily_study_minutes={d2: 30},
        ),
    ]
    summaries: dict[domain.CatalogId, domain.QuestionBlockTelemetrySummary] = {
        sec_1: domain.QuestionBlockTelemetrySummary(
            catalog_id=sec_1,
            total_executed_blocks=1,
            reported_blocks_count=1,
            educational_attempted=0,
            educational_correct=0,
            relevant_attempted=15,
            relevant_correct=12,
            relevant_seconds=1500,
            total_attempted=15,
            total_correct=12,
        ),
        sec_2: domain.QuestionBlockTelemetrySummary(
            catalog_id=sec_2,
            total_executed_blocks=2,
            reported_blocks_count=2,
            educational_attempted=0,
            educational_correct=0,
            relevant_attempted=10,
            relevant_correct=8,
            relevant_seconds=1200,
            total_attempted=10,
            total_correct=8,
        ),
    }
    section_to_subject: dict[domain.CatalogId, domain.CatalogId] = {
        subj_physics: subj_physics,
        sec_1: subj_physics,
        sec_2: subj_physics,
    }

    subj_habits, subj_summaries = domain.rollup_telemetry_to_subjects(
        habits, summaries, section_to_subject
    )
    assert len(subj_habits) == 1
    rolled = subj_habits[0]
    assert rolled.catalog_id == subj_physics
    assert rolled.actual_minutes == 120
    assert rolled.study_minutes == 60
    assert rolled.review_minutes == 25
    assert rolled.timed_question_minutes == 35
    assert rolled.question_blocks_executed_count == 3
    assert rolled.daily_review_minutes == {d1: 20, d2: 5}
    assert rolled.daily_study_minutes == {d1: 70, d2: 50}

    rolled_q = subj_summaries[subj_physics]
    assert rolled_q.relevant_attempted == 25
    assert rolled_q.relevant_seconds == 2700
    assert rolled_q.total_correct == 20

    # Date-indexed pre-exam review rollup preserves leaf SECTION minutes AND adds to SUBJECT
    raw_by_date: dict[date, dict[domain.CatalogId, int]] = {
        d2: {sec_1: 20, sec_2: 15, subj_physics: 10}
    }
    rolled_by_date = domain.rollup_date_catalog_minutes_to_subjects(
        raw_by_date, section_to_subject
    )
    assert rolled_by_date[d2][sec_1] == 20
    assert rolled_by_date[d2][sec_2] == 15
    assert rolled_by_date[d2][subj_physics] == 45


def test_maze_ghalamchi_divergent_section_budgets_never_fabricate_clean_exams() -> None:
    subj_bio = domain.CatalogId(uuid4())
    sec_a = domain.CatalogId(uuid4())
    sec_b = domain.CatalogId(uuid4())
    sec_c = domain.CatalogId(uuid4())

    # Exam 1 (Maze): tests sec_a + sec_b; student has 3 POOR_TIME_MANAGEMENT on sec_a, 2 STILL_NOT_UNDERSTOOD
    exam1_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(subj_bio),
            "score_percentage": 55.0,
            "total_questions": 45,
            "correct_count": 28,
            "wrong_count": 10,
            "unanswered_count": 7,
            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
            "tested_section_ids": [str(sec_a), str(sec_b)],
            "sections": [
                {
                    "section_id": str(sec_a),
                    "wrong_count": 2,
                    "unanswered_count": 1,
                    "uncertain_correct_count": 0,
                    "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
                    "solution_understanding_counts": {
                        "STILL_NOT_UNDERSTOOD": 2,
                        "UNDERSTOOD_WITH_SOLUTION": 1,
                    },
                }
            ],
        }
    ]
    # Exam 2 (Ghalamchi): tests sec_b + sec_c (NOT sec_a!)
    exam2_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(subj_bio),
            "score_percentage": 60.0,
            "total_questions": 45,
            "correct_count": 30,
            "wrong_count": 9,
            "unanswered_count": 6,
            "reasons_count": {},
            "tested_section_ids": [str(sec_b), str(sec_c)],
            "sections": [],
        }
    ]

    exam_records = [
        ("ماز ۱۷ مهر", domain.ExamAnalysisId(uuid4()), exam1_subjects, date(2026, 10, 9)),
        (
            "قلم‌چی ۱۹ مهر",
            domain.ExamAnalysisId(uuid4()),
            exam2_subjects,
            date(2026, 10, 11),
        ),
    ]

    sec_snaps = domain.hydrate_section_snapshots(exam_records)
    # sec_a ONLY tested on Exam 1 -> length 1 (NOT falsely given a clean Exam 2 snapshot!)
    assert len(sec_snaps[sec_a]) == 1
    assert sec_snaps[sec_a][0].total_questions == 45
    assert sec_snaps[sec_a][0].still_not_understood_count == 2
    assert sec_snaps[sec_a][0].catalog_scope is domain.CatalogScope.SECTION
    assert sec_snaps[sec_a][0].subject_id == subj_bio
    # sec_b tested on both exams with 0 errors -> 2 clean snapshots
    assert len(sec_snaps[sec_b]) == 2
    # sec_c tested only on Exam 2
    assert len(sec_snaps[sec_c]) == 1

    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        subj_bio: ("زیست‌شناسی", None),
        sec_a: ("زیست‌شناسی", "گفتار ۱"),
        sec_b: ("زیست‌شناسی", "گفتار ۲"),
        sec_c: ("زیست‌شناسی", "گفتار ۳"),
    }
    sec_signals = domain.evaluate_signals(
        habits=[],
        snapshots=sec_snaps,
        habit_summaries={},
        catalog_names=catalog_names,
    )
    assert len(sec_signals) == 1
    sig_a = sec_signals[0]
    assert sig_a.catalog_id == sec_a
    assert sig_a.stability is domain.PatternStability.ISOLATED
    assert sig_a.clean_exams == ()
    assert sig_a.diagnostic_facts["still_not_understood_count"] == 2
    assert sig_a.diagnostic_facts["catalog_scope"] == "section"

    # Denominator in aggregate_catalog_exam_stats uses subject.total_questions (45),
    # and sec_b (0 errors, tested twice) has total=90, poor_time=0!
    stats = domain.aggregate_catalog_exam_stats([exam1_subjects, exam2_subjects])
    assert stats[sec_a]["total_questions"] == 45
    assert stats[sec_a]["poor_time_count"] == 3
    assert stats[sec_a]["poor_time_rate"] == round(3 / 45, 4)
    assert stats[sec_b]["total_questions"] == 90
    assert stats[sec_b]["poor_time_count"] == 0
    assert stats[sec_c]["total_questions"] == 45


def test_select_active_top2_cap_backlog_wakeup_and_shared_credit_flag() -> None:
    student_id = domain.UserId(uuid4())
    ledger = _empty_ledger(student_id)
    subj_phys = domain.CatalogId(uuid4())
    sec_dual = domain.CatalogId(uuid4())  # Repeats in BOTH Maze & Ghalamchi
    sec_wakeup = domain.CatalogId(uuid4())  # Dormant backlog from 6 weeks ago, now repeating!
    sec_overflow = domain.CatalogId(uuid4())  # Repeats in 1 exam, lower priority -> rank 3 -> DORMANT_BACKLOG
    sec_non_repeat = domain.CatalogId(uuid4())  # Does NOT repeat -> DORMANT_BACKLOG

    # Seed dormant backlog pattern & prescription from 6 weeks ago
    pat_wake = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=sec_wakeup,
        catalog_scope=domain.CatalogScope.SECTION,
        subject_id=subj_phys,
        at=NOW - timedelta(days=42),
    )
    p_wake = ledger.add_prescription(
        pattern_id=pat_wake.id,
        report_id=domain.InsightReportId(uuid4()),
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=sec_wakeup,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.DORMANT_BACKLOG,
        baseline_error_count=4,
        baseline_error_rate=0.1333,
        at=NOW - timedelta(days=42),
    )

    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=10.0
    )

    def _sec_signal(
        sec_id: domain.CatalogId, err_count: int, err_rate: float
    ) -> domain.EvaluatedSignal:
        facts: domain.DiagnosticFactsDict = {
            "time_management_errors": err_count,
            "error_rate": err_rate,
            "total_questions": 30,
            "catalog_scope": domain.CatalogScope.SECTION.value,
        }
        return domain.EvaluatedSignal(
            category=domain.InsightCategory.BOTTLENECK,
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=sec_id,
            catalog_scope=domain.CatalogScope.SECTION,
            subject_id=subj_phys,
            mark_impact=float(err_count),
            headline="کمبود سرعت",
            chart=dummy_chart,
            prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
            action_text="تست زمان‌دار",
            target_minutes=45,
            diagnostic_facts=facts,
            error_rate=err_rate,
            total_questions=30,
        )

    curated_section_signals = [
        _sec_signal(sec_dual, 2, 0.0667),
        _sec_signal(sec_overflow, 5, 0.1667),  # Higher rate than sec_dual, but only 1 exam & not wakeup
        _sec_signal(sec_non_repeat, 6, 0.20),  # Highest rate, but NOT repeating
    ]

    upcoming_context = domain.UpcomingExamContext(
        upcoming_exams_by_section={
            sec_dual: ("ماز ۱ آبان", "قلم‌چی ۳ آبان"),
            sec_wakeup: ("ماز ۱ آبان",),
            sec_overflow: ("قلم‌چی ۳ آبان",),
        },
        upcoming_exam_dates_by_section={
            sec_dual: date(2026, 10, 23),
            sec_wakeup: date(2026, 10, 23),
            sec_overflow: date(2026, 10, 25),
        },
    )
    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        subj_phys: ("فیزیک", None),
        sec_dual: ("فیزیک", "حرکت‌شناسی"),
        sec_wakeup: ("فیزیک", "دینامیک"),
        sec_overflow: ("فیزیک", "نوسان"),
        sec_non_repeat: ("فیزیک", "موج"),
    }
    subject_active_prescriptions: dict[
        domain.CatalogId, domain.PrescriptionType | None
    ] = {subj_phys: domain.PrescriptionType.ADD_TIMED_TESTS}
    empty_locks: dict[
        domain.CatalogId, tuple[domain.PatternType, domain.ClinicalFollowUpData]
    ] = {}
    empty_occ: dict[tuple[domain.PatternType, domain.CatalogId], int] = {}

    selection = domain.select_active_and_backlogged_sections(
        curated_section_signals=curated_section_signals,
        subject_active_prescriptions=subject_active_prescriptions,
        ledger=ledger,
        upcoming_context=upcoming_context,
        suppressed_catalogs=set(),
        unresolved_locks=empty_locks,
        pattern_occurrences=empty_occ,
        catalog_names=catalog_names,
    )

    # Top 2 active: #1 sec_dual (dual provider!), #2 sec_wakeup (woken backlog!)
    assert [s.catalog_id for s in selection.active_sections] == [sec_dual, sec_wakeup]
    assert selection.woken_prescription_ids == (p_wake.id,)

    dual_card, wake_card = selection.active_sections
    assert dual_card.evidence.metrics.diagnostic_facts["is_dual_provider_repeat"] is True
    assert dual_card.evidence.metrics.diagnostic_facts["is_backlog_wakeup"] is False
    assert dual_card.evidence.metrics.diagnostic_facts["shared_credit_with_subject"] is True
    assert dual_card.evidence.metrics.diagnostic_facts["upcoming_exam_titles"] == [
        "ماز ۱ آبان",
        "قلم‌چی ۳ آبان",
    ]
    assert wake_card.evidence.metrics.diagnostic_facts["is_backlog_wakeup"] is True
    assert wake_card.evidence.metrics.diagnostic_facts["shared_credit_with_subject"] is True
    assert wake_card.section_id.startswith("wakeup_sec_")

    # Both sec_non_repeat and rank-3 sec_overflow go to DORMANT_BACKLOG (zero memory loss!)
    backlogged_ids = {b.signal.catalog_id for b in selection.backlogged_signals}
    assert backlogged_ids == {sec_non_repeat, sec_overflow}


def test_shared_compliance_credit_dormant_preservation_and_cross_month_retest_cure() -> (
    None
):
    student_id = domain.UserId(uuid4())
    ledger = _empty_ledger(student_id)
    subj_id = domain.CatalogId(uuid4())
    sec_id = domain.CatalogId(uuid4())
    sec_untested = domain.CatalogId(uuid4())
    report_id = domain.InsightReportId(uuid4())

    old_created_at = NOW - timedelta(days=45)

    pat_subj = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=subj_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=subj_id,
        at=old_created_at,
    )
    p_subj = ledger.add_prescription(
        pattern_id=pat_subj.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=subj_id,
        target_minutes=60,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=5,
        baseline_error_rate=0.1667,
        at=old_created_at,
    )

    pat_sec = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=sec_id,
        catalog_scope=domain.CatalogScope.SECTION,
        subject_id=subj_id,
        at=old_created_at,
    )
    p_sec = ledger.add_prescription(
        pattern_id=pat_sec.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=sec_id,
        target_minutes=45,
        activation_status=domain.PrescriptionActivationStatus.DORMANT_BACKLOG,
        baseline_error_count=4,
        baseline_error_rate=0.1333,
        at=old_created_at,
    )

    pat_untested = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=sec_untested,
        catalog_scope=domain.CatalogScope.SECTION,
        subject_id=subj_id,
        at=old_created_at,
    )
    p_untested = ledger.add_prescription(
        pattern_id=pat_untested.id,
        report_id=report_id,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_catalog_id=sec_untested,
        target_minutes=45,
        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
        baseline_error_count=3,
        baseline_error_rate=0.10,
        at=old_created_at,
    )

    # 1. Shared Compliance Credit: completing 45m timed tests on sec_id credits BOTH sec_id AND subj_id!
    #    And reaching COMPLIED on DORMANT_BACKLOG sec_id auto-transitions it to AWAITING_RETEST!
    updated = ledger.increment_prescription_progress(
        target_catalog_ids=frozenset({sec_id, subj_id}),
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        minutes=45,
        at=NOW - timedelta(days=3),
    )
    assert updated is True
    assert p_sec.current_completed_minutes == 45
    assert p_sec.compliance_status is domain.ComplianceStatus.COMPLIED
    assert p_sec.activation_status is domain.PrescriptionActivationStatus.AWAITING_RETEST
    assert p_subj.current_completed_minutes == 45
    assert p_subj.compliance_status is domain.ComplianceStatus.PENDING

    # 2. Six weeks later, recovery exam tests sec_id (0 errors -> IMPROVED!), does NOT test sec_untested!
    exam_date = date(2026, 11, 20)
    recovery_subjects: list[domain.CompletedExamSubjectDict] = [
        {
            "subject_id": str(subj_id),
            "score_percentage": 78.0,
            "total_questions": 30,
            "correct_count": 24,
            "wrong_count": 3,
            "unanswered_count": 3,
            "reasons_count": {"POOR_TIME_MANAGEMENT": 1},
            "tested_section_ids": [str(sec_id)],
            "sections": [],
        }
    ]
    empty_anchor: dict[date, dict[domain.CatalogId, int]] = {}
    assert (
        domain.evaluate_period_clinical_outcomes(
            ledger=ledger,
            current_exams=[(exam_date, recovery_subjects)],
            anchor_review_minutes_by_date=empty_anchor,
            evaluated_at=NOW,
        )
        is True
    )
    # sec_id was retested 6 weeks later with 0 errors -> IMPROVED!
    assert p_sec.outcome_status is domain.OutcomeStatus.IMPROVED
    assert pat_sec.consecutive_clean_count == 1
    # subj_id dropped from 5/30 (0.1667) to 1/30 (0.0333) -> PARTIALLY_IMPROVED!
    assert p_subj.outcome_status is domain.OutcomeStatus.PARTIALLY_IMPROVED
    # sec_untested was NOT tested -> outcome remains PENDING!
    assert p_untested.outcome_status is domain.OutcomeStatus.PENDING

    # 3. Scope-aware cycle close: subj expires to PARTIALLY_COMPLIED; untested ACTIVE section defers to DORMANT_BACKLOG!
    changed = ledger.close_expired_prescriptions_before(
        cutoff_at=NOW - timedelta(days=1),
        tested_section_ids=frozenset({sec_id}),
    )
    assert p_subj in changed
    subj_status: domain.ComplianceStatus = p_subj.compliance_status
    assert subj_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
    assert p_untested in changed
    assert p_untested.compliance_status is domain.ComplianceStatus.PENDING
    assert (
        p_untested.activation_status
        is domain.PrescriptionActivationStatus.DORMANT_BACKLOG
    )


def test_curate_syncs_prescribed_target_minutes_after_micro_dosing_adaptation() -> None:
    cat_id = domain.CatalogId(uuid4())
    dummy_chart = domain.ChartPayload(
        chart_type=domain.ChartType.RATIO_COMPARISON, student_value=120.0
    )
    facts: domain.DiagnosticFactsDict = {
        "time_management_errors": 4,
        "prescribed_target_minutes": 90,
        "total_questions": 30,
        "error_rate": 0.1333,
    }
    sig = domain.EvaluatedSignal(
        category=domain.InsightCategory.BOTTLENECK,
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=cat_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=cat_id,
        mark_impact=4.0,
        headline="کمبود سرعت",
        chart=dummy_chart,
        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        action_text="تست زمان‌دار (۹۰ دقیقه)",
        target_minutes=90,
        diagnostic_facts=facts,
        error_rate=0.1333,
        total_questions=30,
    )
    follow_up = domain.ClinicalFollowUpData(
        prior_prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
        target_minutes=90,
        completed_minutes=0,
        compliance_status=domain.ComplianceStatus.IGNORED,
        outcome_status=domain.OutcomeStatus.UNRESOLVED,
        previous_errors_count=4,
        current_errors_count=4,
        previous_error_rate=0.1333,
        current_error_rate=0.1333,
    )
    catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {
        cat_id: ("فیزیک", None)
    }
    active_patterns: dict[domain.CatalogId, domain.PatternType] = {}
    unresolved_locks: dict[
        domain.CatalogId, tuple[domain.PatternType, domain.ClinicalFollowUpData]
    ] = {cat_id: (domain.PatternType.SPEED_DEFICIT, follow_up)}

    curated = domain.curate_primary_bottlenecks_per_catalog(
        [sig],
        catalog_names=catalog_names,
        active_patterns_by_catalog=active_patterns,
        unresolved_locks=unresolved_locks,
        suppressed_catalogs=set(),
    )
    assert len(curated) == 1
    assert curated[0].target_minutes == 45
    assert curated[0].diagnostic_facts["prescribed_target_minutes"] == 45
    assert curated[0].diagnostic_facts["adaptation_reason"] == "MICRO_DOSING_RESTART"


def test_student_pattern_enforces_scope_subject_consistency() -> None:
    student_id = domain.UserId(uuid4())
    subj_id = domain.CatalogId(uuid4())
    sec_id = domain.CatalogId(uuid4())
    ledger = _empty_ledger(student_id)

    # SUBJECT scope requires subject_id == catalog_id
    with pytest.raises(domain.InvalidPatternScopeSubjectError):
        ledger.register_pattern_occurrence(
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=subj_id,
            catalog_scope=domain.CatalogScope.SUBJECT,
            subject_id=sec_id,
            at=NOW,
        )

    # SECTION scope requires subject_id != catalog_id
    with pytest.raises(domain.InvalidPatternScopeSubjectError):
        ledger.register_pattern_occurrence(
            pattern_type=domain.PatternType.SPEED_DEFICIT,
            catalog_id=sec_id,
            catalog_scope=domain.CatalogScope.SECTION,
            subject_id=sec_id,
            at=NOW,
        )

    # Valid SUBJECT and SECTION registrations succeed
    subj_pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=subj_id,
        catalog_scope=domain.CatalogScope.SUBJECT,
        subject_id=subj_id,
        at=NOW,
    )
    sec_pat = ledger.register_pattern_occurrence(
        pattern_type=domain.PatternType.SPEED_DEFICIT,
        catalog_id=sec_id,
        catalog_scope=domain.CatalogScope.SECTION,
        subject_id=subj_id,
        at=NOW,
    )
    assert subj_pat.subject_id == subj_id
    assert sec_pat.subject_id == subj_id
