"""Prescription Inactivation and Lifecycle End-to-End Tests.

Covers all 6 clinical and architectural situations where a student's active prescription
transitions to an inactive state (execution completion, cycle expiration, superseding,
pattern resolution, counselor rejection, and post-exam outcome evaluation).
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from redis.asyncio import Redis

from src.core.config import ENVS
from src.modules.events import EventHandlerContext
from src.modules.exam_analysis import domain as exam_domain
from src.modules.insight import domain
from src.modules.insight.application import event_handlers, models
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    InsightReportModel,
    StudentPatternModel,
)
from src.modules.study_planning import domain as study_planning_domain

from .support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    fetch_active_prescriptions,
    fetch_prescription_by_id,
    get_official_chemistry_catalog_id,
    get_official_curriculum_and_subjects,
    make_api_service,
    make_empty_report_content,
    make_worker_service,
    seed_counselor_assignment,
    seed_insight_report,
    seed_student_account_and_profile,
    seed_student_pattern,
    seed_student_prescription,
)


@pytest.mark.e2e
def test_prescription_becomes_inactive_when_target_minutes_complied(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 1: Prescription becomes inactive when therapeutic dosage threshold (90% target) is complied with.

    Clinical Transition Rationale:
    ------------------------------
    1. Initial State:
       - The student receives an actionable prescription: `PrescriptionType.ADD_TIMED_TESTS`
         for Mathematics with `target_minutes = 60`.
       - Initial execution state: `compliance_status = ComplianceStatus.PENDING`,
         `current_completed_minutes = 0`.
    2. Telemetry Ingestion & Incremental Progress:
       - The student logs an initial timed test study block of 40 minutes.
       - Progress accumulates: `current_completed_minutes = 40 < 54` (90% therapeutic dosage), remaining `PENDING`.
       - The student executes a second timed test block of 14 minutes.
       - Total minutes reached: 54 minutes (>= 90% therapeutic threshold of 60 minutes target, despite 54 < 60).
    3. Inactivation Trigger & Invariants:
       - Once `current_completed_minutes * 10 >= target_minutes * 9`, `compliance_status` transitions
         automatically to `ComplianceStatus.COMPLIED`.
       - The prescription is considered clinically and architecturally *inactive for execution*:
         a. It is no longer returned in `get_active_prescriptions`.
         b. Subsequent completed study blocks must not increment progress past compliance.
         c. The prescription enters the awaiting-outcome phase for subsequent mock exams.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="آرمان",
                    last_name="رضایی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=now.date() - timedelta(days=14),
                    period_end_date=now.date(),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now,
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=60,
                )

            # 1. Verify active before study blocks
            async with session_maker.begin() as session:
                active_list = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active_list) == 1
                assert active_list[0].id == prescription_id
                assert (
                    active_list[0].compliance_status is domain.ComplianceStatus.PENDING
                )
                assert active_list[0].current_completed_minutes == 0

            # 2. First study block: 40 minutes (Partial progress, still PENDING)
            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            ev1 = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=now.date(),
                catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                block_kind=study_planning_domain.BlockKind.QUESTIONS,
                question_mode=study_planning_domain.QuestionMode.TIMED,
                duration_minutes=40,
                occurred_at=now,
            )
            await event_handlers.handle_study_block_session_completed(ev1, context)

            async with session_maker.begin() as session:
                rec_40 = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert rec_40 is not None
                assert rec_40.current_completed_minutes == 40
                assert rec_40.compliance_status is domain.ComplianceStatus.PENDING

            # 3. Second study block: 14 minutes (40 + 14 = 54 >= 54 [90% of 60] -> COMPLIED, despite 54 < 60)
            ev2 = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=now.date(),
                catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                block_kind=study_planning_domain.BlockKind.QUESTIONS,
                question_mode=study_planning_domain.QuestionMode.TIMED,
                duration_minutes=14,
                occurred_at=now + timedelta(minutes=10),
            )
            await event_handlers.handle_study_block_session_completed(ev2, context)

            async with session_maker.begin() as session:
                rec_complied = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert rec_complied is not None
                assert rec_complied.current_completed_minutes == 54
                assert (
                    rec_complied.compliance_status is domain.ComplianceStatus.COMPLIED
                )

                # Check get_active_prescriptions excludes completed prescription
                active_after = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active_after) == 0

            # 4. Third block: 30 minutes -> must NOT increment completed minutes further
            ev3 = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=now.date(),
                catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                block_kind=study_planning_domain.BlockKind.QUESTIONS,
                question_mode=study_planning_domain.QuestionMode.TIMED,
                duration_minutes=30,
                occurred_at=now + timedelta(minutes=60),
            )
            await event_handlers.handle_study_block_session_completed(ev3, context)

            async with session_maker.begin() as session:
                rec_final = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert rec_final is not None
                assert rec_final.current_completed_minutes == 54
                assert rec_final.compliance_status is domain.ComplianceStatus.COMPLIED

            await redis_client.aclose()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_prescription_becomes_inactive_ignored_on_cycle_expiration_zero_study(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 2: Prescription becomes inactive (IGNORED) when 14-day observation window expires with zero study.

    Clinical Transition Rationale:
    ------------------------------
    1. Initial State:
       - In period 1, the student received a prescription: `PrescriptionType.ADD_TIMED_TESTS` (60 min).
       - During the subsequent 14 calendar days, the student logged zero timed question study minutes.
    2. Cadence Expiration & Inactivation Trigger:
       - At period close, the scheduler triggers report preparation for period 2.
       - The observation cycle for the previous prescription has expired.
       - Any prescription whose observation window ended without study activity transitions
         to `ComplianceStatus.IGNORED` with `evaluated_at = cutoff_timestamp`.
    3. Inactivity Invariants:
       - The unfulfilled prescription is permanently finalized and archived.
       - It is excluded from `get_active_prescriptions`.
       - The new report cycle can diagnose non-compliance and adapt counseling strategy.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime(2026, 10, 20, 10, 0, tzinfo=domain.TEHRAN)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            # Prescription was issued 18 days ago in a previous period
            old_prescribed_at = now - timedelta(days=18)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="سارا",
                    last_name="احمدی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                repo = PostgresInsightRepository()
                report_1_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_1_id,
                    student_id=student_id,
                    period_start_date=old_prescribed_at.date() - timedelta(days=14),
                    period_end_date=old_prescribed_at.date(),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=old_prescribed_at,
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=report_1_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=60,
                )

                # Set prescribed_at to old date and verify PENDING
                await session.execute(
                    sa.text(
                        "UPDATE insight_student_prescriptions "
                        f"SET prescribed_at = '{old_prescribed_at.isoformat()}' "
                        f"WHERE id = '{prescription_id}'"
                    )
                )

            # Create period 2 report to trigger cycle preparation
            report_id = domain.InsightReportId(uuid4())
            exam_id = domain.ExamAnalysisId(uuid4())
            p2_start = date(2026, 10, 15)
            p2_end = date(2026, 10, 28)

            async with session_maker.begin() as session:
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون سنجش ۲",
                    exam_date=date(2026, 10, 20),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 8,
                            "unanswered_count": 0,
                            "reasons_count": {},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=p2_start,
                    period_end_date=p2_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            await worker_service.prepare_report_signals(report_id)

            # Verify the stale prescription transitioned to IGNORED and is inactive
            async with session_maker.begin() as session:
                rec = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert rec is not None
                assert rec.compliance_status is domain.ComplianceStatus.IGNORED
                assert rec.outcome_status is domain.OutcomeStatus.NOT_EVALUATED
                assert rec.evaluated_at is not None
                assert rec.current_completed_minutes == 0

                active = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active) == 0
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_prescription_becomes_inactive_partially_complied_on_cycle_expiration(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 3: Prescription becomes inactive (PARTIALLY_COMPLIED) on cycle expiration with incomplete minutes.

    Clinical Transition Rationale:
    ------------------------------
    1. Initial State:
       - Student had prescription `ADD_TIMED_TESTS` targeting 60 minutes.
       - Student logged 25 minutes during the 14-day observation window (incomplete).
    2. Cadence Expiration & Inactivation:
       - The observation cycle closed before reaching the 90% therapeutic threshold (54 minutes).
       - Because progress was non-zero but below therapeutic threshold (0 < 25 < 54), the prescription
         transitions to `ComplianceStatus.PARTIALLY_COMPLIED` and `evaluated_at` is stamped.
    3. Inactivity Invariants:
       - The prior partial attempt is finalized so subsequent study sessions in the new period
         do not bleed into the expired period's goal.
       - The prescription is excluded from `get_active_prescriptions`.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime(2026, 10, 20, 10, 0, tzinfo=domain.TEHRAN)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())
            old_prescribed_at = now - timedelta(days=18)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="امیر",
                    last_name="صادقی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                repo = PostgresInsightRepository()
                report_1_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_1_id,
                    student_id=student_id,
                    period_start_date=old_prescribed_at.date() - timedelta(days=14),
                    period_end_date=old_prescribed_at.date(),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=old_prescribed_at,
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=report_1_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=60,
                )

                # Simulate partial study: 25 minutes completed
                await session.execute(
                    sa.text(
                        "UPDATE insight_student_prescriptions "
                        "SET current_completed_minutes = 25, "
                        f"prescribed_at = '{old_prescribed_at.isoformat()}' "
                        f"WHERE id = '{prescription_id}'"
                    )
                )

            report_id = domain.InsightReportId(uuid4())
            exam_id = domain.ExamAnalysisId(uuid4())
            p2_start = date(2026, 10, 15)
            p2_end = date(2026, 10, 28)

            async with session_maker.begin() as session:
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون سنجش ۳",
                    exam_date=date(2026, 10, 20),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 8,
                            "unanswered_count": 0,
                            "reasons_count": {},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=p2_start,
                    period_end_date=p2_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            await worker_service.prepare_report_signals(report_id)

            # Verify the partial prescription transitioned to PARTIALLY_COMPLIED and is inactive
            async with session_maker.begin() as session:
                rec = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert rec is not None
                assert (
                    rec.compliance_status is domain.ComplianceStatus.PARTIALLY_COMPLIED
                )
                assert rec.outcome_status is domain.OutcomeStatus.IMPROVED
                assert rec.evaluated_at is not None
                assert rec.current_completed_minutes == 25

                active = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active) == 0
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_prescription_becomes_inactive_superseded_by_new_cycle_prescription(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 4: Old prescription becomes inactive when superseded by a new cycle prescription.

    Clinical Transition Rationale:
    ------------------------------
    1. Single Active Prescription Invariant:
       - A student must never have multiple conflicting active prescriptions for the same pattern
         and subject simultaneously (e.g. attempting to fulfill both 30m and 45m goals).
    2. Superseding Mechanism:
       - Report 1 issued prescription A (target: 30 minutes).
       - In cycle 2, the synthesizer emits a refreshed prescription B (target: 45 minutes)
         tailored to the latest telemetry volume.
       - Before persisting prescription B, the system supersedes prescription A:
         a. Prescription A's pending state is evaluated and closed (`PARTIALLY_COMPLIED` or `IGNORED`).
         b. `evaluated_at = NOW()` is stamped on prescription A.
       - Prescription B is inserted as the sole active prescription (`compliance_status = PENDING`).
    3. Inactivity Invariants:
       - Prescription A is inactive.
       - `get_active_prescriptions` returns only prescription B.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            presc_a_id = domain.PrescriptionId(uuid4())
            presc_b_id = domain.PrescriptionId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="نیما",
                    last_name="مرادی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                repo = PostgresInsightRepository()
                report_a_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_a_id,
                    student_id=student_id,
                    period_start_date=now.date() - timedelta(days=14),
                    period_end_date=now.date(),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now,
                )
                # Prescription A (target: 30 min, completed: 15 min)
                await seed_student_prescription(
                    session,
                    id=presc_a_id,
                    pattern_id=pattern_id,
                    report_id=report_a_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=30,
                )
                await session.execute(
                    sa.text(
                        "UPDATE insight_student_prescriptions "
                        "SET current_completed_minutes = 15 "
                        f"WHERE id = '{presc_a_id}'"
                    )
                )

            # Cycle 2 runs: supersedes prescription A and registers prescription B
            supersede_time = now + timedelta(days=14)
            report_b_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_b_id,
                    student_id=student_id,
                    period_start_date=now.date(),
                    period_end_date=now.date() + timedelta(days=14),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                ledger.supersede_pending_prescriptions_for_pattern(
                    pattern_id, at=supersede_time
                )
                await repo.save_habit_ledger(session, ledger=ledger)
                await seed_student_prescription(
                    session,
                    id=presc_b_id,
                    pattern_id=pattern_id,
                    report_id=report_b_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=45,
                )

            # Verify Prescription A is superseded and Prescription B is the sole active
            async with session_maker.begin() as session:
                rec_a = await fetch_prescription_by_id(
                    session, prescription_id=presc_a_id
                )
                assert rec_a is not None
                assert (
                    rec_a.compliance_status
                    is domain.ComplianceStatus.PARTIALLY_COMPLIED
                )
                assert rec_a.outcome_status is domain.OutcomeStatus.NOT_EVALUATED
                assert rec_a.evaluated_at == supersede_time

                rec_b = await fetch_prescription_by_id(
                    session, prescription_id=presc_b_id
                )
                assert rec_b is not None
                assert rec_b.compliance_status is domain.ComplianceStatus.PENDING
                assert rec_b.target_minutes == 45
                assert rec_b.current_completed_minutes == 0

                active = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active) == 1
                assert active[0].id == presc_b_id
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_prescription_becomes_inactive_when_parent_pattern_resolved(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 5: Prescription becomes inactive when parent pattern is resolved by clean performance.

    Clinical Transition Rationale:
    ------------------------------
    1. Symptom Resolution Rule:
       - A prescription is a remedial intervention for an active pattern.
       - When the student demonstrates mastery across 2 consecutive exams without the error
         (e.g. 0 time management errors in Mathematics), the parent pattern transitions
         from `CONFIRMED` to `PatternStatus.RESOLVED`.
    2. Inactivation Invariant:
       - Once the underlying bottleneck is cured, any pending prescription for that pattern
         becomes clinically obsolete.
       - The system query `get_active_prescriptions` joins `insight_student_patterns` and
         strictly excludes prescriptions whose parent pattern is `RESOLVED`.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="دانیال",
                    last_name="قاسمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=now.date() - timedelta(days=14),
                    period_end_date=now.date(),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now,
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=45,
                )

            # 1. Verify initially active
            async with session_maker.begin() as session:
                active_before = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active_before) == 1
                assert active_before[0].id == prescription_id

            # 2. Pattern is resolved following clean exam performance
            async with session_maker.begin() as session:
                await session.execute(
                    sa.update(StudentPatternModel)
                    .where(StudentPatternModel.id == pattern_id)
                    .values({StudentPatternModel.status: domain.PatternStatus.RESOLVED})
                )

            # 3. Verify prescription is now inactive because parent pattern is RESOLVED
            async with session_maker.begin() as session:
                active_after = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active_after) == 0
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_prescription_becomes_inactive_when_counselor_rejects_report(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 6: Prescription becomes inactive when counselor reviews and rejects the draft report.

    Clinical Transition Rationale:
    ------------------------------
    1. Counselor Gatekeeping Invariant:
       - When an assigned student's report is synthesized, it enters `PENDING_COUNSELOR_REVIEW`
         along with its proposed prescriptions.
       - Prescriptions in an unapproved report must never be mandated if the counselor rejects the advice.
    2. Rejection Inactivation Trigger:
       - The assigned counselor reviews the draft and calls `counselor_decide(command)` with `decision = "REJECT"`.
       - Report transitions to `InsightReportStatus.REJECTED`.
       - All prescriptions tied to this rejected report are automatically cancelled:
         a. `compliance_status` transitions to `ComplianceStatus.IGNORED`.
         b. `evaluated_at = NOW()` is stamped.
         c. `get_active_prescriptions` excludes prescriptions from rejected reports.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            counselor_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            report_id = domain.InsightReportId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="پریا",
                    last_name="عباسی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )
                await seed_counselor_assignment(
                    session,
                    counselor_id=counselor_id,
                    student_id=student_id,
                    assigned_at=now,
                )

                repo = PostgresInsightRepository()
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now,
                )
                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون سنجش ۶",
                    exam_date=date(2026, 10, 5),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 8,
                            "unanswered_count": 0,
                            "reasons_count": {},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=date(2026, 10, 1),
                    period_end_date=date(2026, 10, 14),
                    status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_minutes=45,
                )

            # 1. Verify prescription is initially active while awaiting review
            async with session_maker.begin() as session:
                active_before = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active_before) == 1
                assert active_before[0].id == prescription_id

            # 2. Counselor rejects the report
            api_service = make_api_service(session_maker, repo, now)
            await api_service.counselor_decide(
                models.CounselorDecisionCommand(
                    report_id=report_id,
                    counselor_id=counselor_id,
                    decision="REJECT",
                )
            )

            # 3. Verify report is REJECTED, prescription is cancelled, and active list is empty
            async with session_maker.begin() as session:
                stmt = sa.select(InsightReportModel).where(
                    InsightReportModel.id == report_id
                )
                rep = (await session.execute(stmt)).scalar_one()
                assert rep.status is domain.InsightReportStatus.REJECTED

                rec = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert rec is not None
                assert rec.compliance_status is domain.ComplianceStatus.IGNORED
                assert rec.outcome_status is domain.OutcomeStatus.NOT_EVALUATED
                assert rec.evaluated_at is not None

                ledger_after = await repo.get_habit_ledger(
                    session, student_id=student_id
                )
                assert all(p.id != prescription_id for p in ledger_after.prescriptions)

                active_after = await fetch_active_prescriptions(
                    session, student_id=student_id
                )
                assert len(active_after) == 0
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_prescription_outcome_finalization_improved_and_unresolved(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 7: Clinical outcome finalization (IMPROVED vs PARTIALLY_IMPROVED vs UNRESOLVED).

    Clinical Transition Rationale:
    ------------------------------
    1. Outcome Evaluation Phase:
       - Once compliance is reached (`compliance_status = COMPLIED`), the prescription enters
         the clinical outcome verification phase (`outcome_status = PENDING`).
    2. Subsequent Exam Analysis:
       - The student takes their next mock exam covering the prescribed subjects.
       - Case A (IMPROVED - Full Elimination):
         - Mathematics: previous exam had 5 `POOR_TIME_MANAGEMENT` errors. Current exam has 0 errors.
         - Complete elimination of the symptom.
         - `outcome_status` transitions to `OutcomeStatus.IMPROVED` and `evaluated_at = NOW()`.
       - Case B (PARTIALLY_IMPROVED - Measurable Reduction):
         - Chemistry: previous exam had 7 `POOR_TIME_MANAGEMENT` errors. Current exam has 2 errors.
         - Errors decreased significantly from 7 to 2 (> 70% reduction).
         - `outcome_status` transitions to `OutcomeStatus.PARTIALLY_IMPROVED` and `evaluated_at = NOW()`.
       - Case C (UNRESOLVED - Symptom Persisted):
         - Physics: previous exam had 3 `POOR_TIME_MANAGEMENT` errors. Current exam still has 3 errors.
         - Despite compliance, the error persisted (suggesting higher dosage or strategy change needed).
         - `outcome_status` transitions to `OutcomeStatus.UNRESOLVED` and `evaluated_at = NOW()`.
    3. Terminal Finalization:
       - Both compliance and clinical outcome have reached terminal states, completely closing
         the prescription's lifecycle.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            (
                curriculum_id,
                math_catalog_id,
                physics_catalog_id,
            ) = get_official_curriculum_and_subjects()
            chem_catalog_id = get_official_chemistry_catalog_id()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            baseline_exam_date = now.date() - timedelta(days=14)
            baseline_exam_id = domain.ExamAnalysisId(uuid4())

            math_pat_id = domain.PatternTrackerId(uuid4())
            chem_pat_id = domain.PatternTrackerId(uuid4())
            phys_pat_id = domain.PatternTrackerId(uuid4())

            math_presc_id = domain.PrescriptionId(uuid4())
            chem_presc_id = domain.PrescriptionId(uuid4())
            phys_presc_id = domain.PrescriptionId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="رویا",
                    last_name="کریمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                repo = PostgresInsightRepository()
                # 1. Baseline Exam 1:
                # Math: 5 errors, Chem: 7 errors, Phys: 3 errors
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=baseline_exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون پایه مرحله ۱",
                    exam_date=baseline_exam_date,
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 8,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 5},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                        {
                            "subject_id": str(chem_catalog_id),
                            "score_percentage": 45.0,
                            "total_questions": 20,
                            "correct_count": 9,
                            "wrong_count": 9,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 7},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                        {
                            "subject_id": str(physics_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 6,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                    ],
                )

                # 2. Seed report, patterns and prescriptions
                report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=now.date() - timedelta(days=14),
                    period_end_date=now.date(),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(),
                )
                for pat_id, presc_id, cat_id, b_cnt, b_rate in [
                    (math_pat_id, math_presc_id, math_catalog_id, 5, 0.25),
                    (chem_pat_id, chem_presc_id, chem_catalog_id, 7, 0.35),
                    (phys_pat_id, phys_presc_id, physics_catalog_id, 3, 0.15),
                ]:
                    await seed_student_pattern(
                        session,
                        id=pat_id,
                        student_id=student_id,
                        pattern_type=domain.PatternType.SPEED_DEFICIT,
                        catalog_id=cat_id,
                        status=domain.PatternStatus.CONFIRMED,
                        detected_at=now,
                    )
                    await seed_student_prescription(
                        session,
                        id=presc_id,
                        pattern_id=pat_id,
                        report_id=report_id,
                        prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                        target_minutes=60,
                        baseline_error_count=b_cnt,
                        baseline_error_rate=b_rate,
                    )

                # All prescriptions were complied with by student
                await session.execute(
                    sa.text(
                        "UPDATE insight_student_prescriptions "
                        "SET compliance_status = 'COMPLIED', current_completed_minutes = 60 "
                        f"WHERE report_id = '{report_id}'"
                    )
                )

            # 3. Next mock exam arrives:
            # - Mathematics: 0 POOR_TIME_MANAGEMENT errors -> IMPROVED (0 errors)
            # - Chemistry: 2 POOR_TIME_MANAGEMENT errors -> PARTIALLY_IMPROVED (7 -> 2)
            # - Physics: 3 POOR_TIME_MANAGEMENT errors -> UNRESOLVED (3 -> 3)
            exam_occurred_at = now + timedelta(days=7)
            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_domain.ExamAnalysisId(uuid4()),
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون جامع سنجش مرحله ۲",
                exam_date=exam_occurred_at.date(),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(math_catalog_id),
                        score_percentage=75.0,
                        total_questions=20,
                        correct_count=15,
                        wrong_count=4,
                        unanswered_count=1,
                        reasons_count={},  # Clean of time errors -> IMPROVED!
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(chem_catalog_id),
                        score_percentage=65.0,
                        total_questions=20,
                        correct_count=13,
                        wrong_count=5,
                        unanswered_count=2,
                        reasons_count={
                            exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 2
                        },  # 7 -> 2: Significant reduction -> PARTIALLY_IMPROVED!
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=55.0,
                        total_questions=20,
                        correct_count=11,
                        wrong_count=6,
                        unanswered_count=3,
                        reasons_count={
                            exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 3
                        },  # 3 -> 3: Error persisted -> UNRESOLVED!
                        tested_section_ids=(),
                    ),
                ),
                occurred_at=exam_occurred_at,
            )
            await event_handlers.handle_exam_analysis_completed(ev, context)

            # 4. Verify terminal outcome evaluations
            async with session_maker.begin() as session:
                math_rec = await fetch_prescription_by_id(
                    session, prescription_id=math_presc_id
                )
                assert math_rec is not None
                assert math_rec.outcome_status is domain.OutcomeStatus.IMPROVED
                assert math_rec.evaluated_at == exam_occurred_at

                chem_rec = await fetch_prescription_by_id(
                    session, prescription_id=chem_presc_id
                )
                assert chem_rec is not None
                assert (
                    chem_rec.outcome_status is domain.OutcomeStatus.PARTIALLY_IMPROVED
                )
                assert chem_rec.evaluated_at == exam_occurred_at

                phys_rec = await fetch_prescription_by_id(
                    session, prescription_id=phys_presc_id
                )
                assert phys_rec is not None
                assert phys_rec.outcome_status is domain.OutcomeStatus.UNRESOLVED
                assert phys_rec.evaluated_at == exam_occurred_at

            await redis_client.aclose()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
