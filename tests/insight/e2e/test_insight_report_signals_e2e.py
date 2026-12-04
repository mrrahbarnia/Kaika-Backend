"""End-to-End tests for prepare_report_signals, multi-exam review anchoring, and complex multi-pattern lifecycles.

Covers real PostgreSQL + Redis Testcontainers integration testing:
1. ANCHOR_PRE_EXAM_REVIEW multi-exam cross-leakage prevention via clamped per-exam averaging.
2. ANCHOR_PRE_EXAM_REVIEW same-day multi-exam window sharing without leakage or penalty.
3. ANCHOR_PRE_EXAM_REVIEW compliance-gated clinical outcome evaluation (PENDING vs UNRESOLVED).
4. Full two-cycle multi-pattern, multi-subject, multi-exam lifecycle combining SPEED_DEFICIT
   and EBBINGHAUS_DECAY from detection to compliance, outcome evaluation, and clean counts.
"""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from redis.asyncio import Redis

from src.core.config import ENVS
from src.modules.events import EventHandlerContext
from src.modules.exam_analysis import domain as exam_domain
from src.modules.insight import domain
from src.modules.insight.application import event_handlers
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.study_planning import domain as study_planning_domain

from .support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    fetch_prescription_by_id,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    make_worker_service,
    seed_insight_report,
    seed_student_account_and_profile,
    seed_student_pattern,
    seed_student_prescription,
)


@pytest.mark.e2e
def test_anchor_pre_exam_review_multi_exam_clamped_averaging_e2e(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 1: Cross-exam review leakage is prevented via clamped per-exam averaging.

    Pedagogical & Mathematical Invariants:
    -------------------------------------
    1. Active Intervention: ANCHOR_PRE_EXAM_REVIEW on Physics with target = 60 minutes.
    2. Student takes 2 exams in the cycle: Wednesday (2026-10-14) and Friday (2026-10-16).
    3. Review Telemetry Ingestion:
       - 80 mins review on Monday (within 48h of Wednesday exam) -> clamped to min(80, 60) = 60.
       - 20 mins review on Thursday (within 48h of Friday exam) -> clamped to min(20, 60) = 20.
    4. Verification:
       - Without clamping/per-exam separation, a naive sum would be 100 mins (exceeding 60 mins).
       - With clamped per-exam averaging: (60 + 20) / 2 = 40 minutes.
       - Compliance finalizes to PARTIALLY_COMPLIED (40 < 54 mins / 90% threshold) once the
         post-creation exams are graded.
       - Because the student logged partial review effort (40 min > 0) and FORGOTTEN errors
         dropped to 0 on both exams, outcome transitions immediately to IMPROVED (earning a
         PRESCRIPTION_MILESTONE) without leaving a lingering zombie prescription in the ledger.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, _, physics_catalog_id = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            # Cycle dates
            c1_start = date(2026, 10, 10)
            c1_end = date(2026, 10, 24)
            wed_exam_date = date(2026, 10, 14)
            fri_exam_date = date(2026, 10, 16)

            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            repo = PostgresInsightRepository()

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="مهدی",
                    last_name="صادقی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                # Seed baseline report and active ANCHOR_PRE_EXAM_REVIEW prescription
                baseline_report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=baseline_report_id,
                    student_id=student_id,
                    period_start_date=c1_start - timedelta(days=14),
                    period_end_date=c1_start,
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=physics_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now - timedelta(days=14),
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=baseline_report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=60,
                    prescribed_at=now - timedelta(days=14),
                )

            # Ingest baseline preceding exam with 4 FORGOTTEN errors
            baseline_exam_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_domain.ExamAnalysisId(uuid4()),
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون پایه فیزیک",
                exam_date=c1_start - timedelta(days=7),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=50.0,
                        total_questions=20,
                        correct_count=10,
                        wrong_count=8,
                        unanswered_count=2,
                        reasons_count={
                            exam_domain.QuestionReason.FORGOTTEN: 4,
                        },
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(baseline_exam_ev, context)

            # Ingest pre-exam review study blocks:
            # 1. 80 mins review on Monday 2026-10-12 (within 48h of Wednesday exam)
            rev_mon = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=date(2026, 10, 12),
                catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                block_kind=study_planning_domain.BlockKind.REVIEW,
                question_mode=None,
                duration_minutes=80,
                occurred_at=datetime(2026, 10, 12, 16, 0, tzinfo=UTC),
            )
            await event_handlers.handle_study_block_session_completed(rev_mon, context)

            # 2. 20 mins review-mode questions on Thursday 2026-10-15 (within 48h of Friday exam)
            rev_thu = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=date(2026, 10, 15),
                catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                block_kind=study_planning_domain.BlockKind.QUESTIONS,
                question_mode=study_planning_domain.QuestionMode.REVIEW,
                duration_minutes=20,
                occurred_at=datetime(2026, 10, 15, 17, 0, tzinfo=UTC),
            )
            await event_handlers.handle_study_block_session_completed(rev_thu, context)

            # Ingest 2 current exams with 0 forgotten errors
            wed_exam_id = exam_domain.ExamAnalysisId(uuid4())
            wed_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=wed_exam_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون فیزیک چهارشنبه",
                exam_date=wed_exam_date,
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=85.0,
                        total_questions=20,
                        correct_count=17,
                        wrong_count=2,
                        unanswered_count=1,
                        reasons_count={},  # Clean of forgotten errors
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(wed_ev, context)

            fri_exam_id = exam_domain.ExamAnalysisId(uuid4())
            fri_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=fri_exam_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.GHALAMCHI,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون فیزیک جمعه",
                exam_date=fri_exam_date,
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=90.0,
                        total_questions=20,
                        correct_count=18,
                        wrong_count=1,
                        unanswered_count=1,
                        reasons_count={},  # Clean of forgotten errors
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(fri_ev, context)

            # Create current report row in GENERATING status
            report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=c1_start,
                    period_end_date=c1_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(
                        domain.ExamAnalysisId(wed_exam_id),
                        domain.ExamAnalysisId(fri_exam_id),
                    ),
                )

            # Execute prepare_report_signals
            worker_service = make_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now,
            )
            prepared = await worker_service.prepare_report_signals(report_id)
            assert prepared.report.id == report_id

            # Verify persisted ledger state
            async with session_maker.begin() as session:
                persisted_pr = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert persisted_pr is not None

                # 1. Clamped per-exam averaging: (min(80, 60) + min(20, 60)) / 2 = 40 minutes
                assert persisted_pr.current_completed_minutes == 40
                assert (
                    persisted_pr.compliance_status
                    is domain.ComplianceStatus.PARTIALLY_COMPLIED
                )

                # 2. Partial compliance + 0 forgotten errors -> IMPROVED (milestone eligible)
                #    and closed cleanly so get_habit_ledger no longer reloads it.
                assert persisted_pr.outcome_status is domain.OutcomeStatus.IMPROVED
                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                assert all(p.id != prescription_id for p in ledger.prescriptions)
                assert any(
                    sec.category is domain.InsightCategory.PRESCRIPTION_MILESTONE
                    and sec.catalog_id == physics_catalog_id
                    for sec in prepared.sections
                )

        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_anchor_pre_exam_review_same_day_exams_e2e(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 2: Same-day multiple exams share the pre-exam review window without penalty or double-counting.

    Pedagogical & Mathematical Invariants:
    -------------------------------------
    1. Active Intervention: ANCHOR_PRE_EXAM_REVIEW on Physics with target = 60 minutes.
    2. Student takes 2 exams on the SAME day: Friday (2026-10-16), e.g. general and specialized tests.
    3. Review Telemetry Ingestion:
       - 60 mins review on Thursday (2026-10-15) within 48h of Friday.
    4. Verification:
       - Both exams look up the Friday 48h window, each finding 60 mins review.
       - Clamped averaging: (min(60, 60) + min(60, 60)) / 2 = 60 minutes.
       - Compliance transitions to COMPLIED (60 >= 54 threshold).
       - Because student complied and forgotten errors dropped to 0, outcome transitions to IMPROVED.
       - Pattern consecutive clean count increments to 1.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, _, physics_catalog_id = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            c1_start = date(2026, 10, 10)
            c1_end = date(2026, 10, 24)
            fri_exam_date = date(2026, 10, 16)

            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            repo = PostgresInsightRepository()

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="سینا",
                    last_name="کاظمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                baseline_report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=baseline_report_id,
                    student_id=student_id,
                    period_start_date=c1_start - timedelta(days=14),
                    period_end_date=c1_start,
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=physics_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now - timedelta(days=14),
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=baseline_report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=60,
                    prescribed_at=now - timedelta(days=14),
                )

            # Baseline preceding exam with 4 forgotten errors
            baseline_exam_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_domain.ExamAnalysisId(uuid4()),
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون پایه فیزیک",
                exam_date=c1_start - timedelta(days=7),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=50.0,
                        total_questions=20,
                        correct_count=10,
                        wrong_count=8,
                        unanswered_count=2,
                        reasons_count={
                            exam_domain.QuestionReason.FORGOTTEN: 4,
                        },
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(baseline_exam_ev, context)

            # Ingest 60 mins review on Thursday 2026-10-15
            rev_thu = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=date(2026, 10, 15),
                catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                block_kind=study_planning_domain.BlockKind.REVIEW,
                question_mode=None,
                duration_minutes=60,
                occurred_at=datetime(2026, 10, 15, 18, 0, tzinfo=UTC),
            )
            await event_handlers.handle_study_block_session_completed(rev_thu, context)

            # Ingest 2 exams both on Friday 2026-10-16
            exam1_id = exam_domain.ExamAnalysisId(uuid4())
            exam1_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam1_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون فیزیک نوبت صبح",
                exam_date=fri_exam_date,
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=85.0,
                        total_questions=20,
                        correct_count=17,
                        wrong_count=2,
                        unanswered_count=1,
                        reasons_count={},
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(exam1_ev, context)

            exam2_id = exam_domain.ExamAnalysisId(uuid4())
            exam2_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam2_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.GHALAMCHI,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون فیزیک نوبت عصر",
                exam_date=fri_exam_date,
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=90.0,
                        total_questions=20,
                        correct_count=18,
                        wrong_count=1,
                        unanswered_count=1,
                        reasons_count={},
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(exam2_ev, context)

            report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=c1_start,
                    period_end_date=c1_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(
                        domain.ExamAnalysisId(exam1_id),
                        domain.ExamAnalysisId(exam2_id),
                    ),
                )

            worker_service = make_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now,
            )
            await worker_service.prepare_report_signals(report_id)

            async with session_maker.begin() as session:
                persisted_pr = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert persisted_pr is not None
                assert persisted_pr.current_completed_minutes == 60
                assert (
                    persisted_pr.compliance_status
                    is domain.ComplianceStatus.COMPLIED
                )
                assert (
                    persisted_pr.outcome_status is domain.OutcomeStatus.IMPROVED
                )

                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                pat = ledger.patterns[(domain.PatternType.EBBINGHAUS_DECAY, physics_catalog_id)]
                assert pat.consecutive_clean_count == 1

        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_anchor_pre_exam_review_compliance_gated_outcomes_e2e(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 3: Non-compliance with persistent/worsened errors transitions outcome to UNRESOLVED.

    Pedagogical Invariant:
    ---------------------
    - Student received ANCHOR_PRE_EXAM_REVIEW (target = 60 min).
    - Student failed to comply (completed only 15 minutes of review).
    - On the subsequent exam, FORGOTTEN errors persisted or worsened (4 errors out of 20 = 20% vs baseline 15%).
    - Outcome status correctly transitions to UNRESOLVED (ineffective or neglected intervention).
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, _, physics_catalog_id = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())

            c1_start = date(2026, 10, 10)
            c1_end = date(2026, 10, 24)
            exam_date = date(2026, 10, 16)

            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            repo = PostgresInsightRepository()

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="سارا",
                    last_name="عباسی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                baseline_report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=baseline_report_id,
                    student_id=student_id,
                    period_start_date=c1_start - timedelta(days=14),
                    period_end_date=c1_start,
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=pattern_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=physics_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=now - timedelta(days=14),
                )
                await seed_student_prescription(
                    session,
                    id=prescription_id,
                    pattern_id=pattern_id,
                    report_id=baseline_report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=60,
                    baseline_error_count=3,
                    baseline_error_rate=0.15,
                    prescribed_at=now - timedelta(days=14),
                )

            # Baseline preceding exam with 3 forgotten errors (3/20 = 15%)
            baseline_exam_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_domain.ExamAnalysisId(uuid4()),
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون پایه فیزیک",
                exam_date=c1_start - timedelta(days=7),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=55.0,
                        total_questions=20,
                        correct_count=11,
                        wrong_count=7,
                        unanswered_count=2,
                        reasons_count={
                            exam_domain.QuestionReason.FORGOTTEN: 3,
                        },
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(baseline_exam_ev, context)

            # Student did only 15 mins review within 48h before exam
            rev_inadequate = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=date(2026, 10, 15),
                catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                block_kind=study_planning_domain.BlockKind.REVIEW,
                question_mode=None,
                duration_minutes=15,
                occurred_at=datetime(2026, 10, 15, 18, 0, tzinfo=UTC),
            )
            await event_handlers.handle_study_block_session_completed(rev_inadequate, context)

            # Exam has 4 forgotten errors (4/20 = 20% > 15% baseline)
            exam_id = exam_domain.ExamAnalysisId(uuid4())
            exam_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون فیزیک اصلی",
                exam_date=exam_date,
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=50.0,
                        total_questions=20,
                        correct_count=10,
                        wrong_count=8,
                        unanswered_count=2,
                        reasons_count={
                            exam_domain.QuestionReason.FORGOTTEN: 4,
                        },
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(exam_ev, context)

            report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=c1_start,
                    period_end_date=c1_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(domain.ExamAnalysisId(exam_id),),
                )

            worker_service = make_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now,
            )
            await worker_service.prepare_report_signals(report_id)

            async with session_maker.begin() as session:
                persisted_pr = await fetch_prescription_by_id(
                    session, prescription_id=prescription_id
                )
                assert persisted_pr is not None
                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                pat = ledger.patterns[(domain.PatternType.EBBINGHAUS_DECAY, physics_catalog_id)]

                assert persisted_pr.current_completed_minutes == 15
                # Compliance finalizes alongside UNRESOLVED outcome so it never lingers as PENDING
                assert (
                    persisted_pr.compliance_status
                    is domain.ComplianceStatus.PARTIALLY_COMPLIED
                )
                # Failed compliance + persistent/worsened errors -> UNRESOLVED
                assert (
                    persisted_pr.outcome_status
                    is domain.OutcomeStatus.UNRESOLVED
                )
                assert all(p.id != prescription_id for p in ledger.prescriptions)
                assert pat.consecutive_clean_count == 0

        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_multi_pattern_multi_exam_two_cycle_lifecycle_e2e(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 4: Complete Two-Cycle, Multi-Subject, Multi-Exam End-to-End Stress Test.

    Comprehensive Pipeline Validation:
    ---------------------------------
    1. Subjects: Mathematics (Computational) & Physics (Descriptive/Formulaic).
    2. Cycle 1 (Diagnostic Cycle: 2026-10-01 to 2026-10-15):
       - Telemetry:
         * Math: 12 daily question blocks (50 min each = 600 min), 0% timed mode. High accuracy (80%).
         * Physics: 150 mins review done on Day 3-5, but 0 mins review within 48h of exams.
       - Exams (Wed 2026-10-12 & Fri 2026-10-14):
         * Math: 6 POOR_TIME_MANAGEMENT errors per exam.
         * Physics: 5 FORGOTTEN errors per exam.
       - prepare_report_signals(Report 1):
         * Math detected as SPEED_DEFICIT -> prescribes ADD_TIMED_TESTS (target 60 min).
         * Physics detected as EBBINGHAUS_DECAY -> prescribes ANCHOR_PRE_EXAM_REVIEW (target 60 min).
         * Both saved in StudentHabitLedger.
    3. Cycle 2 (Remediation & Outcome Cycle: 2026-10-15 to 2026-10-29):
       - Remediation Telemetry Ingestion:
         * Math: Logs 2 timed question blocks (30 min each on 2026-10-18 and 2026-10-22).
           Handler increments ADD_TIMED_TESTS progress to 60m -> COMPLIED.
         * Physics: Logs 60 mins review on 2026-10-25 (within 48h of Wed exam) and
           60 mins review on 2026-10-27 (within 48h of Fri exam).
       - Cycle 2 Exams (Wed 2026-10-26 & Fri 2026-10-28):
         * Math: 0 POOR_TIME_MANAGEMENT errors!
         * Physics: 0 FORGOTTEN errors!
       - prepare_report_signals(Report 2):
         * Multi-exam clamped averaging for Physics: (min(60,60) + min(60,60)) / 2 = 60m -> COMPLIED.
         * Math ADD_TIMED_TESTS outcome evaluates to IMPROVED.
         * Physics ANCHOR_PRE_EXAM_REVIEW outcome evaluates to IMPROVED.
         * Both patterns increment consecutive_clean_count to 1.
         * Pattern stickiness sustains active pattern monitoring across cycles.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, physics_catalog_id = (
                get_official_curriculum_and_subjects()
            )

            student_id = domain.UserId(uuid4())
            now_c1 = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
            now_c2 = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)

            c1_start = date(2026, 10, 1)
            c1_end = date(2026, 10, 15)
            c2_start = date(2026, 10, 15)
            c2_end = date(2026, 10, 29)

            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            repo = PostgresInsightRepository()

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="علیرضا",
                    last_name="شریفی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now_c1,
                )

            # =========================================================================
            # CYCLE 1: INGESTION & DIAGNOSTIC EXECUTION
            # =========================================================================
            # 1. Ingest Math study sessions across Cycle 1 (Practice questions, 0 timed)
            for day_offset in range(1, 13):
                plan_d = c1_start + timedelta(days=day_offset)
                math_ev = study_planning_domain.StudyBlockSessionCompleted(
                    session_id=study_planning_domain.SessionId(uuid4()),
                    plan_id=study_planning_domain.PlanId(uuid4()),
                    block_id=study_planning_domain.PlanBlockId(uuid4()),
                    student_id=study_planning_domain.StudentId(student_id),
                    plan_date=plan_d,
                    catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                    block_kind=study_planning_domain.BlockKind.QUESTIONS,
                    question_mode=study_planning_domain.QuestionMode.PRACTICE,
                    duration_minutes=50,
                    occurred_at=datetime.combine(plan_d, datetime.min.time(), tzinfo=UTC),
                )
                await event_handlers.handle_study_block_session_completed(math_ev, context)

                # Question report: High accuracy (80% correct) -> Foundational Mastery passes
                q_ev = study_planning_domain.QuestionReportSubmitted(
                    plan_id=study_planning_domain.PlanId(uuid4()),
                    block_id=math_ev.block_id,
                    student_id=study_planning_domain.StudentId(student_id),
                    plan_date=plan_d,
                    catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                    question_mode=study_planning_domain.QuestionMode.PRACTICE,
                    actual_question_count=20,
                    correct_question_count=16,
                    wrong_question_count=4,
                    unanswered_question_count=0,
                )
                await event_handlers.handle_question_report_submitted(q_ev, context)

            # 2. Ingest Physics review sessions (150 mins early in cycle on days 3, 4, 5)
            for day_offset in (3, 4, 5):
                plan_d = c1_start + timedelta(days=day_offset)
                phys_ev = study_planning_domain.StudyBlockSessionCompleted(
                    session_id=study_planning_domain.SessionId(uuid4()),
                    plan_id=study_planning_domain.PlanId(uuid4()),
                    block_id=study_planning_domain.PlanBlockId(uuid4()),
                    student_id=study_planning_domain.StudentId(student_id),
                    plan_date=plan_d,
                    catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                    block_kind=study_planning_domain.BlockKind.REVIEW,
                    question_mode=None,
                    duration_minutes=50,
                    occurred_at=datetime.combine(plan_d, datetime.min.time(), tzinfo=UTC),
                )
                await event_handlers.handle_study_block_session_completed(phys_ev, context)

            # 3. Ingest Cycle 1 Exams (Wed 2026-10-12 & Fri 2026-10-14)
            season_id = exam_domain.ExamSeasonId(uuid4())
            c1_wed_id = exam_domain.ExamAnalysisId(uuid4())
            c1_wed_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=c1_wed_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=season_id,
                exam_title="آزمون جامع ۱ مهر",
                exam_date=date(2026, 10, 12),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(math_catalog_id),
                        score_percentage=60.0,
                        total_questions=30,
                        correct_count=18,
                        wrong_count=8,
                        unanswered_count=4,
                        reasons_count={
                            exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 6,
                        },
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=55.0,
                        total_questions=25,
                        correct_count=14,
                        wrong_count=8,
                        unanswered_count=3,
                        reasons_count={
                            exam_domain.QuestionReason.FORGOTTEN: 5,
                        },
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(c1_wed_ev, context)

            c1_fri_id = exam_domain.ExamAnalysisId(uuid4())
            c1_fri_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=c1_fri_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.GHALAMCHI,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=season_id,
                exam_title="آزمون جامع ۲ مهر",
                exam_date=date(2026, 10, 14),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(math_catalog_id),
                        score_percentage=55.0,
                        total_questions=30,
                        correct_count=17,
                        wrong_count=8,
                        unanswered_count=5,
                        reasons_count={
                            exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 6,
                        },
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=50.0,
                        total_questions=25,
                        correct_count=13,
                        wrong_count=9,
                        unanswered_count=3,
                        reasons_count={
                            exam_domain.QuestionReason.FORGOTTEN: 5,
                        },
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(c1_fri_ev, context)

            # Create Report 1 in GENERATING
            report_c1_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_c1_id,
                    student_id=student_id,
                    period_start_date=c1_start,
                    period_end_date=c1_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(
                        domain.ExamAnalysisId(c1_wed_id),
                        domain.ExamAnalysisId(c1_fri_id),
                    ),
                )

            worker_c1 = make_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now_c1,
            )
            prep_c1 = await worker_c1.prepare_report_signals(report_c1_id)

            # Verify Cycle 1 signals: Math has SPEED_DEFICIT, Physics has EBBINGHAUS_DECAY
            curated_types = {s.pattern_type for s in prep_c1.curated_signals}
            assert domain.PatternType.SPEED_DEFICIT in curated_types
            assert domain.PatternType.EBBINGHAUS_DECAY in curated_types

            # Verify generated prescriptions
            math_sig = next(
                s for s in prep_c1.curated_signals if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            phys_sig = next(
                s for s in prep_c1.curated_signals if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert math_sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert phys_sig.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
            assert phys_sig.target_minutes == 30

            # Register prescriptions in ledger for Cycle 2
            math_pr_id = domain.PrescriptionId(uuid4())
            phys_pr_id = domain.PrescriptionId(uuid4())
            async with session_maker.begin() as session:
                ledger_c1 = await repo.get_habit_ledger(session, student_id=student_id)
                pat_math = ledger_c1.register_pattern_occurrence(
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    catalog_scope=domain.CatalogScope.SUBJECT,
                    subject_id=math_catalog_id,
                    at=now_c1,
                )
                pat_phys = ledger_c1.register_pattern_occurrence(
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=physics_catalog_id,
                    catalog_scope=domain.CatalogScope.SUBJECT,
                    subject_id=physics_catalog_id,
                    at=now_c1,
                )
                p_m = ledger_c1.add_prescription(
                    pattern_id=pat_math.id,
                    report_id=report_c1_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_catalog_id=math_catalog_id,
                    target_minutes=60,
                    activation_status=domain.PrescriptionActivationStatus.ACTIVE,
                    baseline_error_count=6,
                    baseline_error_rate=0.20,
                    at=now_c1,
                )
                p_m.id = math_pr_id
                p_p = ledger_c1.add_prescription(
                    pattern_id=pat_phys.id,
                    report_id=report_c1_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_catalog_id=physics_catalog_id,
                    target_minutes=phys_sig.target_minutes,
                    activation_status=domain.PrescriptionActivationStatus.ACTIVE,
                    baseline_error_count=5,
                    baseline_error_rate=0.20,
                    at=now_c1,
                )
                p_p.id = phys_pr_id
                await repo.save_habit_ledger(session, ledger=ledger_c1)

            # =========================================================================
            # CYCLE 2: REMEDIATION, MULTI-EXAM EXECUTION & OUTCOME EVALUATION
            # =========================================================================
            # 1. Math Remediation: Student completes two 30-min timed blocks
            for d in (date(2026, 10, 18), date(2026, 10, 22)):
                timed_ev = study_planning_domain.StudyBlockSessionCompleted(
                    session_id=study_planning_domain.SessionId(uuid4()),
                    plan_id=study_planning_domain.PlanId(uuid4()),
                    block_id=study_planning_domain.PlanBlockId(uuid4()),
                    student_id=study_planning_domain.StudentId(student_id),
                    plan_date=d,
                    catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                    block_kind=study_planning_domain.BlockKind.QUESTIONS,
                    question_mode=study_planning_domain.QuestionMode.TIMED,
                    duration_minutes=30,
                    occurred_at=datetime.combine(d, datetime.min.time(), tzinfo=UTC),
                )
                await event_handlers.handle_study_block_session_completed(timed_ev, context)

            # 2. Physics Remediation: Per-exam 48h review matching per-exam target (30m each):
            # - 30 mins review on 2026-10-25 (within 48h of Wed 2026-10-26)
            phys_rev1 = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=date(2026, 10, 25),
                catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                block_kind=study_planning_domain.BlockKind.REVIEW,
                question_mode=None,
                duration_minutes=30,
                occurred_at=datetime(2026, 10, 25, 17, 0, tzinfo=UTC),
            )
            await event_handlers.handle_study_block_session_completed(phys_rev1, context)

            # - 30 mins review questions on 2026-10-27 (within 48h of Fri 2026-10-28)
            phys_rev2 = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=date(2026, 10, 27),
                catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                block_kind=study_planning_domain.BlockKind.QUESTIONS,
                question_mode=study_planning_domain.QuestionMode.REVIEW,
                duration_minutes=30,
                occurred_at=datetime(2026, 10, 27, 18, 0, tzinfo=UTC),
            )
            await event_handlers.handle_study_block_session_completed(phys_rev2, context)

            # 3. Ingest Cycle 2 Exams (Wed 2026-10-26 & Fri 2026-10-28) with 0 errors!
            c2_wed_id = exam_domain.ExamAnalysisId(uuid4())
            c2_wed_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=c2_wed_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=season_id,
                exam_title="آزمون جامع ۳ آبان",
                exam_date=date(2026, 10, 26),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(math_catalog_id),
                        score_percentage=90.0,
                        total_questions=30,
                        correct_count=27,
                        wrong_count=3,
                        unanswered_count=0,
                        reasons_count={},  # Clean of time errors!
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=85.0,
                        total_questions=25,
                        correct_count=21,
                        wrong_count=3,
                        unanswered_count=1,
                        reasons_count={},  # Clean of forgotten errors!
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(c2_wed_ev, context)

            c2_fri_id = exam_domain.ExamAnalysisId(uuid4())
            c2_fri_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=c2_fri_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.GHALAMCHI,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=season_id,
                exam_title="آزمون جامع ۴ آبان",
                exam_date=date(2026, 10, 28),
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(math_catalog_id),
                        score_percentage=95.0,
                        total_questions=30,
                        correct_count=28,
                        wrong_count=2,
                        unanswered_count=0,
                        reasons_count={},  # Clean of time errors!
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=90.0,
                        total_questions=25,
                        correct_count=22,
                        wrong_count=2,
                        unanswered_count=1,
                        reasons_count={},  # Clean of forgotten errors!
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(c2_fri_ev, context)

            # Create Report 2 in GENERATING
            report_c2_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_c2_id,
                    student_id=student_id,
                    period_start_date=c2_start,
                    period_end_date=c2_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(
                        domain.ExamAnalysisId(c2_wed_id),
                        domain.ExamAnalysisId(c2_fri_id),
                    ),
                )

            worker_c2 = make_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now_c2,
            )
            await worker_c2.prepare_report_signals(report_c2_id)

            # Assert final persisted state across both patterns & prescriptions
            async with session_maker.begin() as session:
                pr_math_final = await fetch_prescription_by_id(
                    session, prescription_id=math_pr_id
                )
                assert pr_math_final is not None
                pr_phys_final = await fetch_prescription_by_id(
                    session, prescription_id=phys_pr_id
                )
                assert pr_phys_final is not None

                ledger_c2 = await repo.get_habit_ledger(session, student_id=student_id)
                pat_math_final = ledger_c2.patterns[(domain.PatternType.SPEED_DEFICIT, math_catalog_id)]
                pat_phys_final = ledger_c2.patterns[(domain.PatternType.EBBINGHAUS_DECAY, physics_catalog_id)]

                # Math: Timed tests complied (30+30 = 60m), 0 errors -> IMPROVED
                assert pr_math_final.current_completed_minutes == 60
                assert pr_math_final.compliance_status is domain.ComplianceStatus.COMPLIED
                assert pr_math_final.outcome_status is domain.OutcomeStatus.IMPROVED
                assert pat_math_final.consecutive_clean_count == 1

                # Physics: Anchored pre-exam review complied via per-exam average (30+30)/2 = 30m
                assert pr_phys_final.current_completed_minutes == 30
                assert pr_phys_final.compliance_status is domain.ComplianceStatus.COMPLIED
                assert pr_phys_final.outcome_status is domain.OutcomeStatus.IMPROVED
                assert pat_phys_final.consecutive_clean_count == 1

        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_anchor_zero_minutes_not_evaluated_retry_idempotency_and_short_period_horizon_e2e(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 5: Zero-minute anchor unearned-cure closure, retry idempotency, 48h grace, and 30d horizon.

    Verifies end-to-end against PostgreSQL + Alembic:
    1. An active ANCHOR_PRE_EXAM_REVIEW (Physics, created 10 days earlier) with 0 pre-exam review
       minutes and 0 FORGOTTEN errors closes immediately to (IGNORED, NOT_EVALUATED) — no unearned
       cure, no PRESCRIPTION_MILESTONE, and not reloaded as a zombie by get_habit_ledger.
    2. Re-running prepare_report_signals (simulating an LLM synthesis retry) is idempotent on
       prescription compliance/outcome state.
    3. A second ANCHOR_PRE_EXAM_REVIEW (Math) created 1 day before an exam is protected by the
       2-day grace window AND survives a short 4-day admin-triggered period (< 30d fixed horizon).
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, physics_catalog_id = (
                get_official_curriculum_and_subjects()
            )

            student_id = domain.UserId(uuid4())
            # Short 4-day admin-triggered period: Oct 15 - Oct 18
            period_start = date(2026, 10, 15)
            period_end = date(2026, 10, 18)
            now = datetime(2026, 10, 18, 20, 0, tzinfo=UTC)
            exam_date = date(2026, 10, 17)

            phys_pat_id = domain.PatternTrackerId(uuid4())
            phys_pr_id = domain.PrescriptionId(uuid4())
            math_pat_id = domain.PatternTrackerId(uuid4())
            math_pr_id = domain.PrescriptionId(uuid4())

            redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            repo = PostgresInsightRepository()

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="مهسا",
                    last_name="موسوی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                baseline_report_id = domain.InsightReportId(uuid4())
                await seed_insight_report(
                    session,
                    id=baseline_report_id,
                    student_id=student_id,
                    period_start_date=date(2026, 10, 1),
                    period_end_date=date(2026, 10, 14),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(),
                )
                await seed_student_pattern(
                    session,
                    id=phys_pat_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=physics_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=datetime(2026, 10, 8, 12, 0, tzinfo=UTC),
                )
                await seed_student_prescription(
                    session,
                    id=phys_pr_id,
                    pattern_id=phys_pat_id,
                    report_id=baseline_report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=45,
                    baseline_error_count=4,
                    baseline_error_rate=0.20,
                    prescribed_at=datetime(2026, 10, 8, 12, 0, tzinfo=UTC),
                )

                # Math anchor created Oct 16 (only 1 day before Oct 17 exam -> inside 48h grace window)
                await seed_student_pattern(
                    session,
                    id=math_pat_id,
                    student_id=student_id,
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=math_catalog_id,
                    status=domain.PatternStatus.CONFIRMED,
                    detected_at=datetime(2026, 10, 16, 12, 0, tzinfo=UTC),
                )
                await seed_student_prescription(
                    session,
                    id=math_pr_id,
                    pattern_id=math_pat_id,
                    report_id=baseline_report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_minutes=45,
                    baseline_error_count=4,
                    baseline_error_rate=0.20,
                    prescribed_at=datetime(2026, 10, 16, 12, 0, tzinfo=UTC),
                )

            # Student takes Oct 17 exam with 0 FORGOTTEN errors in both subjects and 0 pre-exam review
            exam_id = exam_domain.ExamAnalysisId(uuid4())
            exam_ev = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون چهارروزه مهر",
                exam_date=exam_date,
                subjects=(
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(physics_catalog_id),
                        score_percentage=85.0,
                        total_questions=20,
                        correct_count=17,
                        wrong_count=2,
                        unanswered_count=1,
                        reasons_count={},
                        tested_section_ids=(),
                    ),
                    exam_domain.ExamSubjectScorePayload(
                        subject_id=exam_domain.SubjectId(math_catalog_id),
                        score_percentage=85.0,
                        total_questions=20,
                        correct_count=17,
                        wrong_count=2,
                        unanswered_count=1,
                        reasons_count={},
                        tested_section_ids=(),
                    ),
                ),
            )
            await event_handlers.handle_exam_analysis_completed(exam_ev, context)

            report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=period_start,
                    period_end_date=period_end,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(domain.ExamAnalysisId(exam_id),),
                )

            worker_service = make_worker_service(
                session_maker=session_maker, repo=repo, clock=now
            )
            prepared_1 = await worker_service.prepare_report_signals(report_id)
            # Simulate retry after LLM timeout
            prepared_2 = await worker_service.prepare_report_signals(report_id)

            assert not any(
                sec.category is domain.InsightCategory.PRESCRIPTION_MILESTONE
                for sec in prepared_1.sections
            )
            assert not any(
                sec.category is domain.InsightCategory.PRESCRIPTION_MILESTONE
                for sec in prepared_2.sections
            )

            async with session_maker.begin() as session:
                phys_rec = await fetch_prescription_by_id(
                    session, prescription_id=phys_pr_id
                )
                assert phys_rec is not None
                assert phys_rec.current_completed_minutes == 0
                assert phys_rec.compliance_status is domain.ComplianceStatus.IGNORED
                assert phys_rec.outcome_status is domain.OutcomeStatus.NOT_EVALUATED

                # Math anchor was inside 48h grace window -> skipped & kept alive for 30d horizon
                math_rec = await fetch_prescription_by_id(
                    session, prescription_id=math_pr_id
                )
                assert math_rec is not None
                assert math_rec.compliance_status is domain.ComplianceStatus.PENDING
                assert math_rec.outcome_status is domain.OutcomeStatus.PENDING

                # get_habit_ledger reloads only pending Math anchor, never closed Physics zombie
                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                reloaded_ids = {p.id for p in ledger.prescriptions}
                assert phys_pr_id not in reloaded_ids
                assert math_pr_id in reloaded_ids

            await redis_client.aclose()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
