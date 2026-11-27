"""Event handlers concurrent ingestion and idempotency end-to-end tests."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from redis.asyncio import Redis

from src.core.config import ENVS
from src.modules.counselor_relations import domain as counselor_domain
from src.modules.events import EventHandlerContext
from src.modules.exam_analysis import domain as exam_domain
from src.modules.insight import domain
from src.modules.insight.application import event_handlers
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    BlockQuestionResultModel,
    DailyTelemetryModel,
    EventReceiptModel,
    StudentPrescriptionModel,
    StudyPlanProjectionModel,
)
from src.modules.study import domain as study_domain
from src.modules.study_planning import domain as study_planning_domain

from .support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    seed_insight_report,
    seed_student_account_and_profile,
)


@pytest.mark.e2e
def test_concurrent_study_block_session_completed_idempotency(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests concurrent delivery of StudyBlockSessionCompleted with identical event_id.

    Verifies:
    1. Only 1 receipt is recorded in insight_event_receipts.
    2. Daily telemetry minutes and counts are NOT duplicated.
    3. Prescription progress minutes are only credited once.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())
            report_id = domain.InsightReportId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="علیرضا",
                    last_name="صادقی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                repo = PostgresInsightRepository()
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

                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                pat = ledger.register_pattern_occurrence(
                    pattern_type=domain.PatternType.SPEED_DEFICIT,
                    catalog_id=math_catalog_id,
                    catalog_scope=domain.CatalogScope.SUBJECT,
                    subject_id=math_catalog_id,
                    at=now,
                )
                pat.id = pattern_id
                ledger.add_prescription(
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_catalog_id=math_catalog_id,
                    target_minutes=60,
                    activation_status=domain.PrescriptionActivationStatus.ACTIVE,
                    baseline_error_count=4,
                    baseline_error_rate=0.20,
                    at=now,
                    id=prescription_id,
                )
                await repo.save_habit_ledger(session, ledger=ledger)

            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            event = study_planning_domain.StudyBlockSessionCompleted(
                session_id=study_planning_domain.SessionId(uuid4()),
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=study_planning_domain.PlanBlockId(uuid4()),
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=now.date(),
                catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                block_kind=study_planning_domain.BlockKind.QUESTIONS,
                question_mode=study_planning_domain.QuestionMode.TIMED,
                duration_minutes=30,
                occurred_at=now,
            )

            # Fire 5 concurrent identical handler executions
            await asyncio.gather(
                *[
                    event_handlers.handle_study_block_session_completed(event, context)
                    for _ in range(5)
                ]
            )

            async with session_maker.begin() as session:
                # 1. Exactly one receipt recorded
                receipt_count = await session.scalar(
                    sa.select(sa.func.count(EventReceiptModel.event_id)).where(
                        EventReceiptModel.event_id == event.event_id,
                        EventReceiptModel.handler_name
                        == "insight.handle_study_block_session_completed",
                    )
                )
                assert receipt_count == 1

                # 2. Daily telemetry updated with exactly 30 minutes (not 150)
                telemetry = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == now.date(),
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                assert telemetry is not None
                assert telemetry.actual_minutes == 30
                assert telemetry.timed_question_minutes == 30
                assert telemetry.question_blocks_executed_count == 1

                # 3. Prescription credited with exactly 30 minutes (not 150)
                presc = await session.scalar(
                    sa.select(StudentPrescriptionModel).where(
                        StudentPrescriptionModel.id == prescription_id
                    )
                )
                assert presc is not None
                assert presc.current_completed_minutes == 30
                assert presc.compliance_status is domain.ComplianceStatus.PENDING

        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_handle_study_session_completed_live_stopwatch_concurrency(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests concurrent processing of live stopwatch sessions (StudySessionCompleted).

    Verifies:
    1. Uncategorized live study session correctly populates insight_daily_telemetry.
    2. Concurrent delivery with the same event_id records exactly 1 receipt.
    3. Minutes are not duplicated.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="مهدی",
                    last_name="قاسمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            started_at = now - timedelta(minutes=45)
            completed_at = now

            event = study_domain.StudySessionCompleted(
                session_id=study_domain.SessionId(uuid4()),
                room_id=study_domain.RoomId(uuid4()),
                user_id=study_domain.UserId(student_id),
                catalog_id=study_domain.CatalogId(math_catalog_id),
                started_at=started_at,
                completed_at=completed_at,
                plan_block_id=None,
                occurred_at=completed_at,
            )

            # Fire 4 concurrent identical events
            await asyncio.gather(
                *[
                    event_handlers.handle_study_session_completed(event, context)
                    for _ in range(4)
                ]
            )

            event_date = completed_at.astimezone(domain.TEHRAN).date()

            async with session_maker.begin() as session:
                receipt_count = await session.scalar(
                    sa.select(sa.func.count(EventReceiptModel.event_id)).where(
                        EventReceiptModel.event_id == event.event_id,
                        EventReceiptModel.handler_name
                        == "insight.handle_study_session_completed",
                    )
                )
                assert receipt_count == 1

                telemetry = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == event_date,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                assert telemetry is not None
                assert telemetry.study_minutes == 45
                assert telemetry.actual_minutes == 45
                assert telemetry.unplanned_minutes == 45

        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_handle_question_report_submitted_concurrency(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests concurrent processing of QuestionReportSubmitted.

    Verifies:
    1. Question results correctly saved in insight_block_question_results.
    2. Concurrent identical events record exactly 1 receipt and do not duplicate rows.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            block_id = study_planning_domain.PlanBlockId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="نرگس",
                    last_name="مرادی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            event = study_planning_domain.QuestionReportSubmitted(
                plan_id=study_planning_domain.PlanId(uuid4()),
                block_id=block_id,
                student_id=study_planning_domain.StudentId(student_id),
                plan_date=now.date(),
                catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                question_mode=study_planning_domain.QuestionMode.TIMED,
                actual_question_count=20,
                correct_question_count=14,
                wrong_question_count=4,
                unanswered_question_count=2,
                occurred_at=now,
            )

            # Fire 4 concurrent identical events
            await asyncio.gather(
                *[
                    event_handlers.handle_question_report_submitted(event, context)
                    for _ in range(4)
                ]
            )

            async with session_maker.begin() as session:
                receipt_count = await session.scalar(
                    sa.select(sa.func.count(EventReceiptModel.event_id)).where(
                        EventReceiptModel.event_id == event.event_id,
                        EventReceiptModel.handler_name
                        == "insight.handle_question_report_submitted",
                    )
                )
                assert receipt_count == 1

                res = await session.scalar(
                    sa.select(BlockQuestionResultModel).where(
                        BlockQuestionResultModel.block_id
                        == domain.PlanBlockId(block_id)
                    )
                )
                assert res is not None
                assert res.attempted_count == 20
                assert res.correct_count == 14
                assert res.wrong_count == 4
                assert res.unanswered_count == 2
                assert res.question_mode is domain.TelemetryQuestionMode.TIMED

        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_anchor_pre_exam_review_compliance_pre_exam_window(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests ANCHOR_PRE_EXAM_REVIEW compliance progress on ExamAnalysisCompleted.

    Clinical Transition Rationale:
    ------------------------------
    1. A student has an active prescription: `ANCHOR_PRE_EXAM_REVIEW` for Mathematics with target 60 min.
    2. In the 48 hours immediately preceding the exam (e.g. 2 days before the exam), the student logs
       50 minutes of review study.
    3. The exam is conducted and `ExamAnalysisCompleted` arrives.
    4. `handle_exam_analysis_completed` records the exam so period-close evaluation queries the 2-day pre-exam telemetry window.
    5. Concurrent duplicate delivery of the same exam event is handled idempotently without double-crediting.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            pattern_id = domain.PatternTrackerId(uuid4())
            prescription_id = domain.PrescriptionId(uuid4())
            report_id = domain.InsightReportId(uuid4())
            exam_analysis_id = exam_domain.ExamAnalysisId(uuid4())
            exam_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="پویا",
                    last_name="عباسی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

                repo = PostgresInsightRepository()
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=date(2026, 10, 1),
                    period_end_date=date(2026, 10, 14),
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(),
                )

                # Set up active ANCHOR_PRE_EXAM_REVIEW prescription
                ledger = await repo.get_habit_ledger(session, student_id=student_id)
                pat = ledger.register_pattern_occurrence(
                    pattern_type=domain.PatternType.EBBINGHAUS_DECAY,
                    catalog_id=math_catalog_id,
                    catalog_scope=domain.CatalogScope.SUBJECT,
                    subject_id=math_catalog_id,
                    at=now,
                )
                pat.id = pattern_id
                ledger.add_prescription(
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_catalog_id=math_catalog_id,
                    target_minutes=60,
                    activation_status=domain.PrescriptionActivationStatus.ACTIVE,
                    baseline_error_count=3,
                    baseline_error_rate=0.15,
                    at=now,
                    id=prescription_id,
                )
                await repo.save_habit_ledger(session, ledger=ledger)

                # Log review telemetry in the 48h window preceding exam_date (2026-10-12: 50 min review)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 12),
                    catalog_id=math_catalog_id,
                    study_minutes=20,
                    review_minutes=50,
                )

            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            exam_subject = exam_domain.ExamSubjectScorePayload(
                subject_id=exam_domain.SubjectId(math_catalog_id),
                score_percentage=70.0,
                total_questions=20,
                correct_count=14,
                wrong_count=4,
                unanswered_count=2,
                reasons_count={exam_domain.QuestionReason.FORGOTTEN: 1},
                tested_section_ids=(),
            )
            exam_event = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_analysis_id,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(curriculum_id),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="آزمون آزمایشی تثبیت مرور",
                exam_date=exam_date,
                subjects=(exam_subject,),
                occurred_at=now,
            )

            # Fire 3 concurrent identical exam completed events
            await asyncio.gather(
                *[
                    event_handlers.handle_exam_analysis_completed(exam_event, context)
                    for _ in range(3)
                ]
            )

            async with session_maker.begin() as session:
                receipt_count = await session.scalar(
                    sa.select(sa.func.count(EventReceiptModel.event_id)).where(
                        EventReceiptModel.event_id == exam_event.event_id,
                        EventReceiptModel.handler_name
                        == "insight.handle_exam_analysis_completed",
                    )
                )
                assert receipt_count == 1

                # Progress was credited with exactly 50 minutes (not 150 min)
                presc = await session.scalar(
                    sa.select(StudentPrescriptionModel).where(
                        StudentPrescriptionModel.id == prescription_id
                    )
                )
                assert presc is not None
                assert presc.current_completed_minutes == 50
                assert presc.compliance_status is domain.ComplianceStatus.PENDING

        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_study_plan_lifecycle_sync_idempotency_and_out_of_order_guards(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests StudyPlanCreated/Revised/Deleted planned_minutes sync and ordering guards.

    Verifies:
    1. Concurrent duplicate StudyPlanCreated records 1 receipt and exact planned_minutes.
    2. StudyPlanRevised computes exact per-catalog deltas (increase, remove, add) and updates projections.
    3. Stale revision events are ignored without altering telemetry or blocks.
    4. StudyPlanDeleted subtracts planned_minutes back to 0, deletes block rows, and marks tombstone.
    5. Out-of-order Deleted before Created and Revised before Created converge cleanly.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, physics_catalog_id = (
                get_official_curriculum_and_subjects()
            )

            now = datetime.now(UTC)
            plan_date = now.astimezone(domain.TEHRAN).date() + timedelta(days=3)
            student_id = domain.UserId(uuid4())
            extra_catalog_id = domain.CatalogId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="کیان",
                    last_name="رحیمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )

            # 1. StudyPlanCreated with concurrent duplicate delivery
            plan_1_id = study_planning_domain.PlanId(uuid4())
            created_event = study_planning_domain.StudyPlanCreated(
                plan_id=plan_1_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                plan_date=plan_date,
                blocks=(
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                        block_kind=study_planning_domain.BlockKind.STUDY,
                        planned_minutes=60,
                    ),
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(physics_catalog_id),
                        block_kind=study_planning_domain.BlockKind.QUESTIONS,
                        planned_minutes=45,
                        question_mode=study_planning_domain.QuestionMode.TIMED,
                    ),
                ),
                occurred_at=now,
            )

            await asyncio.gather(
                *[
                    event_handlers.handle_study_plan_created(created_event, context)
                    for _ in range(4)
                ]
            )

            async with session_maker.begin() as session:
                receipt_count = await session.scalar(
                    sa.select(sa.func.count(EventReceiptModel.event_id)).where(
                        EventReceiptModel.event_id == created_event.event_id,
                        EventReceiptModel.handler_name
                        == "insight.handle_study_plan_created",
                    )
                )
                assert receipt_count == 1

                math_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                phys_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == physics_catalog_id,
                    )
                )
                assert math_tel is not None and math_tel.planned_minutes == 60
                assert phys_tel is not None and phys_tel.planned_minutes == 45

                proj = await session.scalar(
                    sa.select(StudyPlanProjectionModel).where(
                        StudyPlanProjectionModel.plan_id == domain.PlanId(plan_1_id)
                    )
                )
                assert proj is not None
                assert proj.revision == 1
                assert len(proj.blocks) == 2
                assert proj.blocks[0]["block_kind"] == "study"
                assert proj.blocks[1]["question_mode"] == "timed"

            # 2. StudyPlanRevised (rev 2): Math 60 -> 90, Physics 45 -> 0, Extra 0 -> 30
            revised_v2 = study_planning_domain.StudyPlanRevised(
                plan_id=plan_1_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                revision=2,
                plan_date=plan_date,
                blocks=(
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                        block_kind=study_planning_domain.BlockKind.REVIEW,
                        planned_minutes=90,
                    ),
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(extra_catalog_id),
                        block_kind=study_planning_domain.BlockKind.VIDEO,
                        planned_minutes=30,
                    ),
                ),
                occurred_at=now + timedelta(minutes=10),
            )
            await event_handlers.handle_study_plan_revised(revised_v2, context)

            # 3. Stale revision (rev 2 with new event_id) must be ignored
            stale_rev = study_planning_domain.StudyPlanRevised(
                plan_id=plan_1_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                revision=2,
                plan_date=plan_date,
                blocks=(
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                        block_kind=study_planning_domain.BlockKind.STUDY,
                        planned_minutes=999,
                    ),
                ),
                occurred_at=now + timedelta(minutes=11),
            )
            await event_handlers.handle_study_plan_revised(stale_rev, context)

            async with session_maker.begin() as session:
                math_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                phys_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == physics_catalog_id,
                    )
                )
                extra_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == extra_catalog_id,
                    )
                )
                assert math_tel is not None and math_tel.planned_minutes == 90
                assert phys_tel is not None and phys_tel.planned_minutes == 0
                assert extra_tel is not None and extra_tel.planned_minutes == 30

            # 4. StudyPlanDeleted subtracts remaining planned minutes back to 0
            deleted_event = study_planning_domain.StudyPlanDeleted(
                plan_id=plan_1_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                plan_date=plan_date,
                occurred_at=now + timedelta(minutes=20),
            )
            await event_handlers.handle_study_plan_deleted(deleted_event, context)

            async with session_maker.begin() as session:
                proj = await session.scalar(
                    sa.select(StudyPlanProjectionModel).where(
                        StudyPlanProjectionModel.plan_id == domain.PlanId(plan_1_id)
                    )
                )
                assert proj is not None and proj.is_deleted is True

                math_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                extra_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == extra_catalog_id,
                    )
                )
                assert math_tel is not None and math_tel.planned_minutes == 0
                assert extra_tel is not None and extra_tel.planned_minutes == 0

            # 5. Out-of-order Deleted arriving BEFORE Created creates tombstone so late Created is ignored
            plan_2_id = study_planning_domain.PlanId(uuid4())
            out_of_order_delete = study_planning_domain.StudyPlanDeleted(
                plan_id=plan_2_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                plan_date=plan_date,
                occurred_at=now + timedelta(minutes=30),
            )
            late_create = study_planning_domain.StudyPlanCreated(
                plan_id=plan_2_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                plan_date=plan_date,
                blocks=(
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                        block_kind=study_planning_domain.BlockKind.STUDY,
                        planned_minutes=120,
                    ),
                ),
                occurred_at=now + timedelta(minutes=25),
            )
            await event_handlers.handle_study_plan_deleted(out_of_order_delete, context)
            await event_handlers.handle_study_plan_created(late_create, context)

            # 6. Out-of-order Revised (rev 2) arriving BEFORE Created (rev 1) converges cleanly
            plan_3_id = study_planning_domain.PlanId(uuid4())
            plan_3_date = plan_date + timedelta(days=1)
            early_rev_2 = study_planning_domain.StudyPlanRevised(
                plan_id=plan_3_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                revision=2,
                plan_date=plan_3_date,
                blocks=(
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                        block_kind=study_planning_domain.BlockKind.STUDY,
                        planned_minutes=75,
                    ),
                ),
                occurred_at=now + timedelta(minutes=40),
            )
            late_create_3 = study_planning_domain.StudyPlanCreated(
                plan_id=plan_3_id,
                student_id=study_planning_domain.StudentId(student_id),
                creator_id=study_planning_domain.CreatorId(student_id),
                plan_date=plan_3_date,
                blocks=(
                    study_planning_domain.PlannedLearningBlockPayload(
                        block_id=study_planning_domain.PlanBlockId(uuid4()),
                        catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                        block_kind=study_planning_domain.BlockKind.STUDY,
                        planned_minutes=50,
                    ),
                ),
                occurred_at=now + timedelta(minutes=35),
            )
            await event_handlers.handle_study_plan_revised(early_rev_2, context)
            await event_handlers.handle_study_plan_created(late_create_3, context)

            async with session_maker.begin() as session:
                # Plan 2 ignored -> plan_date math still 0
                math_tel = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_date,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                assert math_tel is not None and math_tel.planned_minutes == 0

                # Plan 3 kept rev 2 (75 min) and backfilled earlier plan_created_at
                math_tel_3 = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == plan_3_date,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                assert math_tel_3 is not None and math_tel_3.planned_minutes == 75

                proj_3 = await session.scalar(
                    sa.select(StudyPlanProjectionModel).where(
                        StudyPlanProjectionModel.plan_id == domain.PlanId(plan_3_id)
                    )
                )
                assert proj_3 is not None
                assert proj_3.revision == 2
                assert proj_3.plan_created_at == late_create_3.occurred_at

        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_simultaneous_self_and_counselor_plans_and_disconnect_cleanup(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests simultaneous SELF + COUNSELOR planned_minutes and CounselorRelationDisconnected cleanup.

    Verifies:
    1. SELF and COUNSELOR plans on the same date sum cleanly into planned_minutes.
    2. CounselorRelationDisconnected removes future (> tehran_date) counselor plans created <= occurred_at.
    3. Past/today counselor plans and future SELF plans remain completely intact.
    4. Concurrent duplicate disconnect deliveries execute idempotently without double-subtracting.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, physics_catalog_id = (
                get_official_curriculum_and_subjects()
            )

            now = datetime.now(UTC)
            today_tehran = now.astimezone(domain.TEHRAN).date()
            yesterday = today_tehran - timedelta(days=1)
            tomorrow = today_tehran + timedelta(days=1)

            student_id = domain.UserId(uuid4())
            counselor_id = domain.UserId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="هلیا",
                    last_name="کریمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            context = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )

            past_counselor_plan_id = study_planning_domain.PlanId(uuid4())
            today_counselor_plan_id = study_planning_domain.PlanId(uuid4())
            future_counselor_plan_id = study_planning_domain.PlanId(uuid4())
            future_self_plan_id = study_planning_domain.PlanId(uuid4())

            plan_created_at = now - timedelta(hours=2)

            for plan_event in (
                study_planning_domain.StudyPlanCreated(
                    plan_id=past_counselor_plan_id,
                    student_id=study_planning_domain.StudentId(student_id),
                    creator_id=study_planning_domain.CreatorId(counselor_id),
                    plan_date=yesterday,
                    blocks=(
                        study_planning_domain.PlannedLearningBlockPayload(
                            block_id=study_planning_domain.PlanBlockId(uuid4()),
                            catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                            block_kind=study_planning_domain.BlockKind.STUDY,
                            planned_minutes=60,
                        ),
                    ),
                    occurred_at=plan_created_at,
                ),
                study_planning_domain.StudyPlanCreated(
                    plan_id=today_counselor_plan_id,
                    student_id=study_planning_domain.StudentId(student_id),
                    creator_id=study_planning_domain.CreatorId(counselor_id),
                    plan_date=today_tehran,
                    blocks=(
                        study_planning_domain.PlannedLearningBlockPayload(
                            block_id=study_planning_domain.PlanBlockId(uuid4()),
                            catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                            block_kind=study_planning_domain.BlockKind.STUDY,
                            planned_minutes=45,
                        ),
                    ),
                    occurred_at=plan_created_at,
                ),
                study_planning_domain.StudyPlanCreated(
                    plan_id=future_counselor_plan_id,
                    student_id=study_planning_domain.StudentId(student_id),
                    creator_id=study_planning_domain.CreatorId(counselor_id),
                    plan_date=tomorrow,
                    blocks=(
                        study_planning_domain.PlannedLearningBlockPayload(
                            block_id=study_planning_domain.PlanBlockId(uuid4()),
                            catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                            block_kind=study_planning_domain.BlockKind.STUDY,
                            planned_minutes=90,
                        ),
                        study_planning_domain.PlannedLearningBlockPayload(
                            block_id=study_planning_domain.PlanBlockId(uuid4()),
                            catalog_id=study_planning_domain.CatalogId(
                                physics_catalog_id
                            ),
                            block_kind=study_planning_domain.BlockKind.REVIEW,
                            planned_minutes=30,
                        ),
                    ),
                    occurred_at=plan_created_at,
                ),
                study_planning_domain.StudyPlanCreated(
                    plan_id=future_self_plan_id,
                    student_id=study_planning_domain.StudentId(student_id),
                    creator_id=study_planning_domain.CreatorId(student_id),
                    plan_date=tomorrow,
                    blocks=(
                        study_planning_domain.PlannedLearningBlockPayload(
                            block_id=study_planning_domain.PlanBlockId(uuid4()),
                            catalog_id=study_planning_domain.CatalogId(math_catalog_id),
                            block_kind=study_planning_domain.BlockKind.QUESTIONS,
                            planned_minutes=60,
                            question_mode=study_planning_domain.QuestionMode.PRACTICE,
                        ),
                    ),
                    occurred_at=plan_created_at,
                ),
            ):
                await event_handlers.handle_study_plan_created(plan_event, context)

            # Verify simultaneous SELF + COUNSELOR sum before disconnect
            async with session_maker.begin() as session:
                tomorrow_math = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == tomorrow,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                assert tomorrow_math is not None
                assert tomorrow_math.planned_minutes == 150

            # Disconnect counselor with concurrent duplicate delivery
            disconnect_event = counselor_domain.CounselorRelationDisconnected(
                invitation_id=counselor_domain.InvitationId(uuid4()),
                counselor_id=counselor_domain.CounselorId(counselor_id),
                student_id=counselor_domain.StudentId(student_id),
                disconnected_by=student_id,
                occurred_at=now,
            )
            await asyncio.gather(
                *[
                    event_handlers.handle_counselor_relation_disconnected(
                        disconnect_event, context
                    )
                    for _ in range(3)
                ]
            )

            async with session_maker.begin() as session:
                receipt_count = await session.scalar(
                    sa.select(sa.func.count(EventReceiptModel.event_id)).where(
                        EventReceiptModel.event_id == disconnect_event.event_id,
                        EventReceiptModel.handler_name
                        == "insight.handle_counselor_relation_disconnected",
                    )
                )
                assert receipt_count == 1

                # Yesterday & today counselor plans remain intact
                yesterday_math = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == yesterday,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                today_math = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == today_tehran,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                assert yesterday_math is not None and yesterday_math.planned_minutes == 60
                assert today_math is not None and today_math.planned_minutes == 45

                # Tomorrow counselor minutes removed, SELF plan 60m preserved
                tomorrow_math = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == tomorrow,
                        DailyTelemetryModel.catalog_id == math_catalog_id,
                    )
                )
                tomorrow_phys = await session.scalar(
                    sa.select(DailyTelemetryModel).where(
                        DailyTelemetryModel.student_id == student_id,
                        DailyTelemetryModel.date == tomorrow,
                        DailyTelemetryModel.catalog_id == physics_catalog_id,
                    )
                )
                assert tomorrow_math is not None and tomorrow_math.planned_minutes == 60
                assert tomorrow_phys is not None and tomorrow_phys.planned_minutes == 0

                # Projection tombstones match expected scope
                future_c_proj = await session.scalar(
                    sa.select(StudyPlanProjectionModel).where(
                        StudyPlanProjectionModel.plan_id
                        == domain.PlanId(future_counselor_plan_id)
                    )
                )
                future_s_proj = await session.scalar(
                    sa.select(StudyPlanProjectionModel).where(
                        StudyPlanProjectionModel.plan_id
                        == domain.PlanId(future_self_plan_id)
                    )
                )
                today_c_proj = await session.scalar(
                    sa.select(StudyPlanProjectionModel).where(
                        StudyPlanProjectionModel.plan_id
                        == domain.PlanId(today_counselor_plan_id)
                    )
                )
                assert future_c_proj is not None and future_c_proj.is_deleted is True
                assert future_s_proj is not None and future_s_proj.is_deleted is False
                assert today_c_proj is not None and today_c_proj.is_deleted is False

        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())
