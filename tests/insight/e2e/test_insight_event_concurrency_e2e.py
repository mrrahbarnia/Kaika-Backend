"""Event handlers concurrent ingestion and idempotency end-to-end tests."""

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
from src.modules.insight.application import event_handlers
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    BlockQuestionResultModel,
    DailyTelemetryModel,
    EventReceiptModel,
    StudentPrescriptionModel,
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
                await repo.add_report(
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
                    at=now,
                )
                pat.id = pattern_id
                ledger.add_prescription(
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ADD_TIMED_TESTS,
                    target_catalog_id=math_catalog_id,
                    target_minutes=60,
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
                        BlockQuestionResultModel.block_id == block_id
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
    2. In the 72 hours immediately preceding the exam (e.g. 2 days before the exam), the student logs
       50 minutes of review study.
    3. The exam is conducted and `ExamAnalysisCompleted` arrives.
    4. `handle_exam_analysis_completed` queries the 3-day pre-exam telemetry window and credits the 50
       minutes toward `ANCHOR_PRE_EXAM_REVIEW`.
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
                await repo.add_report(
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
                    at=now,
                )
                pat.id = pattern_id
                ledger.add_prescription(
                    pattern_id=pattern_id,
                    report_id=report_id,
                    prescription_type=domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW,
                    target_catalog_id=math_catalog_id,
                    target_minutes=60,
                    at=now,
                    id=prescription_id,
                )
                await repo.save_habit_ledger(session, ledger=ledger)

                # Log review telemetry in the 72h window preceding exam_date (2026-10-12: 50 min review)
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
            )
            exam_event = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_analysis_id,
                student_id=exam_domain.UserId(student_id),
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
