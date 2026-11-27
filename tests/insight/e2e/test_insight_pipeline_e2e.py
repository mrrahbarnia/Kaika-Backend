"""Bi-weekly scheduler generation and narrative worker synthesis end-to-end tests."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa

from src.modules.events import event_type_for
from src.modules.events.infrastructure.db_models import OutboxEvent
from src.modules.insight import application, domain
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    InsightReportExamModel,
    InsightReportModel,
    StudentPatternModel,
    StudentPrescriptionModel,
)

from .support import (
    ContainerEndpoints,
    MockNarrativeSynthesizer,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    make_scheduler_service,
    make_worker_service,
    seed_counselor_assignment,
    seed_insight_report,
    seed_student_account_and_profile,
)


@pytest.mark.e2e
def test_biweekly_scheduler_generation_tri_state_segmentation(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests 14-day scheduler batch generation and tri-state student segmentation.

    1. Segment 1 (Active with Exam): Generates InsightReport in GENERATING status.
    2. Segment 2 (Active without Exam): Emits StudentExamAnalysisNudgeRequested event to Outbox.
    3. Segment 3 (Inactive): Skipped silently without database or outbox overhead.
    4. Period Singularity & Idempotency: Subsequent runs for the same period skip duplicates.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            start_date = date(2024, 5, 1)
            end_date = date(2024, 5, 14)

            # Student 1: Segment 1 (Active with Exam)
            student_1_id = domain.UserId(uuid4())
            # Student 2: Segment 2 (Active without Exam)
            student_2_id = domain.UserId(uuid4())
            # Student 3: Segment 3 (Inactive)
            student_3_id = domain.UserId(uuid4())
            # Student 4: Segment 3 (Planned only, zero actual study minutes, zero exams)
            student_4_id = domain.UserId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_1_id,
                    curriculum_id=curriculum_id,
                    first_name="سارا",
                    last_name="احمدی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )
                await seed_student_account_and_profile(
                    session,
                    student_id=student_2_id,
                    curriculum_id=curriculum_id,
                    first_name="رضا",
                    last_name="حسینی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )
                await seed_student_account_and_profile(
                    session,
                    student_id=student_3_id,
                    curriculum_id=curriculum_id,
                    first_name="مریم",
                    last_name="کاظمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )
                await seed_student_account_and_profile(
                    session,
                    student_id=student_4_id,
                    curriculum_id=curriculum_id,
                    first_name="سینا",
                    last_name="نوری",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            exam_1_id = domain.ExamAnalysisId(uuid4())

            async with session_maker.begin() as session:
                # Student 1: Record completed exam in window
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_1_id,
                    student_id=student_1_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون سنجش مهر",
                    exam_date=date(2024, 5, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 6,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 4},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                # Student 2: Record daily study telemetry (120 mins) but NO exam
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_2_id,
                    date=date(2024, 5, 5),
                    catalog_id=math_catalog_id,
                    planned_minutes=0,
                    actual_minutes=120,
                    study_minutes=60,
                    review_minutes=60,
                )

                # Student 3: Zero telemetry, zero exams

                # Student 4: Planned minutes only (actual_minutes=0), zero exams -> Inactive
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_4_id,
                    date=date(2024, 5, 6),
                    catalog_id=math_catalog_id,
                    planned_minutes=90,
                    actual_minutes=0,
                )

                run_id = domain.GenerationRunId(uuid4())
                run = domain.InsightGenerationRun.request(
                    id=run_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    requested_by_user_id=domain.UserId(uuid4()),
                    at=now,
                )
                await repo.add_generation_run(session, run=run)

            scheduler_service = make_scheduler_service(session_maker, repo, now)

            # Execute batch generation via generation run
            count = await scheduler_service.execute_generation_run(
                run_id=run_id, batch_size=10
            )
            assert count == 1  # Only Student 1 generated a report

            async with session_maker.begin() as session:
                # Student 1 verification: Report in GENERATING status linked to run_id
                s1_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.student_id == student_1_id,
                        InsightReportModel.period_start_date == start_date,
                        InsightReportModel.period_end_date == end_date,
                    )
                )
                assert s1_report is not None
                assert s1_report.generation_run_id == run_id
                assert s1_report.status is domain.InsightReportStatus.GENERATING

                # Exam association in link table
                exam_link = await session.scalar(
                    sa.select(InsightReportExamModel).where(
                        InsightReportExamModel.report_id == s1_report.id,
                        InsightReportExamModel.exam_analysis_id == exam_1_id,
                    )
                )
                assert exam_link is not None

                # Student 2 verification: No report, but nudge event in Outbox
                s2_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.student_id == student_2_id,
                    )
                )
                assert s2_report is None

                nudge_events = (
                    await session.scalars(
                        sa.select(OutboxEvent).where(
                            OutboxEvent.event_type
                            == event_type_for(domain.StudentExamAnalysisNudgeRequested)
                        )
                    )
                ).all()
                nudge_record = next(
                    (
                        e
                        for e in nudge_events
                        if e.payload.get("data", {}).get("student_id")
                        == str(student_2_id)
                    ),
                    None,
                )
                assert nudge_record is not None
                payload_data: dict[str, Any] = nudge_record.payload.get("data", {})
                assert payload_data["period_start_date"] == str(start_date)
                assert payload_data["period_end_date"] == str(end_date)
                assert payload_data["study_minutes"] == 120

                # Student 3 & Student 4 verification: No report, no nudge
                s3_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.student_id == student_3_id,
                    )
                )
                assert s3_report is None

                s4_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.student_id == student_4_id,
                    )
                )
                assert s4_report is None

                assert not any(
                    e.payload.get("data", {}).get("student_id")
                    in {str(student_3_id), str(student_4_id)}
                    for e in nudge_events
                )

            # Period Singularity / Idempotency: Re-running completed generation run is idempotent
            count_rerun = await scheduler_service.execute_generation_run(
                run_id=run_id, batch_size=10
            )
            assert count_rerun == 1

        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_worker_synthesis_assigned_counselor_pipeline(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests narrative worker synthesis for a student with an assigned counselor.

    Verifies:
    1. Report transitions from GENERATING -> PENDING_COUNSELOR_REVIEW.
    2. Narrative text and structured sections assembled.
    3. InsightReportAwaitingCounselor event emitted to Outbox.
    4. Patterns persisted in insight_student_patterns.
    5. Prescriptions persisted in insight_student_prescriptions.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            counselor_id = domain.UserId(uuid4())
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)
            exam_id = domain.ExamAnalysisId(uuid4())
            report_id = domain.InsightReportId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="امیر",
                    last_name="رضایی",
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
            async with session_maker.begin() as session:
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون آزمایشی ۱",
                    exam_date=date(2026, 10, 10),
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
                        }
                    ],
                )
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(exam_id,),
                )

            mock_synth = MockNarrativeSynthesizer()
            worker_service = make_worker_service(
                session_maker, repo, now, synthesizer=mock_synth
            )

            await worker_service.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=report_id)
            )

            async with session_maker.begin() as session:
                # 1. Report status: PENDING_COUNSELOR_REVIEW
                report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert report is not None
                assert (
                    report.status is domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW
                )
                assert report.published_at is None
                assert report.report_content.get("general_narrative") != ""

                # 2. Outbox event: InsightReportAwaitingCounselor
                outbox_events = (
                    await session.scalars(
                        sa.select(OutboxEvent).where(
                            OutboxEvent.event_type
                            == event_type_for(domain.InsightReportAwaitingCounselor)
                        )
                    )
                ).all()
                outbox_event = next(
                    (
                        e
                        for e in outbox_events
                        if e.payload.get("data", {}).get("report_id") == str(report_id)
                    ),
                    None,
                )
                assert outbox_event is not None

                # 3. Pattern persisted in DB
                pat = await session.scalar(
                    sa.select(StudentPatternModel).where(
                        StudentPatternModel.student_id == student_id,
                        StudentPatternModel.catalog_id == math_catalog_id,
                        StudentPatternModel.pattern_type
                        == domain.PatternType.SPEED_DEFICIT,
                    )
                )
                assert pat is not None
                assert pat.status is domain.PatternStatus.EMERGING

                # 4. Prescription persisted in DB
                presc = await session.scalar(
                    sa.select(StudentPrescriptionModel).where(
                        StudentPrescriptionModel.pattern_id == pat.id,
                        StudentPrescriptionModel.prescription_type
                        == domain.PrescriptionType.ADD_TIMED_TESTS,
                    )
                )
                assert presc is not None
                assert presc.compliance_status is domain.ComplianceStatus.PENDING

        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_worker_synthesis_independent_student_pipeline(
    insight_containers: ContainerEndpoints,
) -> None:
    """Tests narrative worker synthesis for an independent student without counselor.

    Verifies:
    1. Report transitions directly from GENERATING -> PUBLISHED.
    2. published_at is set.
    3. InsightReportPublished event (is_auto_released=False) emitted to Outbox.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)
            exam_id = domain.ExamAnalysisId(uuid4())
            report_id = domain.InsightReportId(uuid4())

            # Student without counselor assignment (independent)
            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="نیما",
                    last_name="شریفی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون مستقل ۱",
                    exam_date=date(2026, 10, 10),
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
                        }
                    ],
                )
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(exam_id,),
                )

            mock_synth = MockNarrativeSynthesizer()
            worker_service = make_worker_service(
                session_maker, repo, now, synthesizer=mock_synth
            )

            await worker_service.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=report_id)
            )

            async with session_maker.begin() as session:
                report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert report is not None
                assert report.status is domain.InsightReportStatus.PUBLISHED
                assert report.published_at == now

                outbox_events = (
                    await session.scalars(
                        sa.select(OutboxEvent).where(
                            OutboxEvent.event_type
                            == event_type_for(domain.InsightReportPublished)
                        )
                    )
                ).all()
                outbox_event = next(
                    (
                        e
                        for e in outbox_events
                        if e.payload.get("data", {}).get("report_id") == str(report_id)
                    ),
                    None,
                )
                assert outbox_event is not None
                payload_data: dict[str, Any] = outbox_event.payload.get("data", {})
                assert payload_data["is_auto_released"] is False

        finally:
            await engine.dispose()

    asyncio.run(scenario())
