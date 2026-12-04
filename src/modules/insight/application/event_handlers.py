from uuid import UUID

from uuid6 import uuid7

from src.modules.counselor_relations.domain import CounselorRelationDisconnected
from src.modules.events import (
    EventHandlerContext,
    OutboxWriter,
    register_event,
    register_handler,
)
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis.domain import ExamAnalysisCompleted
from src.modules.learning_directory.application import CatalogItemLookup
from src.modules.learning_directory.infra import PostgresCatalogItemLookup
from src.modules.study.domain import StudySessionCompleted
from src.modules.study_planning.domain import (
    PlannedLearningBlockPayload,
    QuestionReportSubmitted,
    StudyBlockSessionCompleted,
    StudyPlanCreated,
    StudyPlanDeleted,
    StudyPlanRevised,
)

from .. import domain
from ..infra import PlannedBlockInput, PostgresInsightRepository
from .services import InsightSchedulerService

register_event(domain.InsightPeriodGenerationRequested)
register_event(domain.InsightReportAwaitingCounselor)
register_event(domain.InsightReportPublished)
register_event(domain.StudentExamAnalysisNudgeRequested)


def _translate_planned_blocks(
    blocks: tuple[PlannedLearningBlockPayload, ...],
) -> tuple[PlannedBlockInput, ...]:
    return tuple(
        PlannedBlockInput(
            block_id=domain.PlanBlockId(block.block_id),
            catalog_id=domain.CatalogId(block.catalog_id),
            block_kind=domain.TelemetryBlockKind(block.block_kind.value),
            planned_minutes=block.planned_minutes,
            question_mode=(
                domain.TelemetryQuestionMode(block.question_mode.value)
                if block.question_mode is not None
                else None
            ),
        )
        for block in blocks
    )


@register_handler(domain.InsightPeriodGenerationRequested)
async def handle_insight_period_generation_requested(
    event: domain.InsightPeriodGenerationRequested,
    context: EventHandlerContext,
) -> None:
    # Intentionally does NOT pre-record an event receipt before execution finishes:
    # execute_generation_run persists chunk-level cursor progress (last_processed_student_id)
    # and is idempotent once COMPLETED, so mid-batch crashes resume cleanly on Outbox retry.
    service = InsightSchedulerService(
        repo=PostgresInsightRepository(),
        session_maker=context.session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )
    await service.execute_generation_run(run_id=event.run_id)


@register_handler(StudyPlanCreated)
async def handle_study_plan_created(
    event: StudyPlanCreated,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_study_plan_created"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.apply_study_plan_created(
            session,
            plan_id=domain.PlanId(event.plan_id),
            student_id=domain.UserId(event.student_id),
            creator_id=domain.UserId(event.creator_id),
            plan_date=event.plan_date,
            occurred_at=event.occurred_at,
            blocks=_translate_planned_blocks(event.blocks),
        )


@register_handler(StudyPlanRevised)
async def handle_study_plan_revised(
    event: StudyPlanRevised,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_study_plan_revised"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.apply_study_plan_revised(
            session,
            plan_id=domain.PlanId(event.plan_id),
            student_id=domain.UserId(event.student_id),
            creator_id=domain.UserId(event.creator_id),
            revision=event.revision,
            plan_date=event.plan_date,
            occurred_at=event.occurred_at,
            blocks=_translate_planned_blocks(event.blocks),
        )


@register_handler(StudyPlanDeleted)
async def handle_study_plan_deleted(
    event: StudyPlanDeleted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_study_plan_deleted"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.apply_study_plan_deleted(
            session,
            plan_id=domain.PlanId(event.plan_id),
            student_id=domain.UserId(event.student_id),
            creator_id=domain.UserId(event.creator_id),
            plan_date=event.plan_date,
            occurred_at=event.occurred_at,
        )


@register_handler(CounselorRelationDisconnected)
async def handle_counselor_relation_disconnected(
    event: CounselorRelationDisconnected,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_counselor_relation_disconnected"
    cutoff_date = event.occurred_at.astimezone(domain.TEHRAN).date()
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.delete_future_counselor_plan_projections(
            session,
            student_id=domain.UserId(event.student_id),
            counselor_id=domain.UserId(event.counselor_id),
            cutoff_date=cutoff_date,
            created_before_or_at=event.occurred_at,
        )


@register_handler(StudyBlockSessionCompleted)
async def handle_study_block_session_completed(
    event: StudyBlockSessionCompleted,
    context: EventHandlerContext,
) -> None:
    if event.duration_minutes <= 0:
        return

    handler_name = "insight.handle_study_block_session_completed"
    catalog_lookup: CatalogItemLookup = PostgresCatalogItemLookup()

    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        student_id = domain.UserId(event.student_id)
        catalog_id = domain.CatalogId(event.catalog_id)
        date = event.plan_date
        duration = event.duration_minutes

        domain_block_kind = domain.TelemetryBlockKind(event.block_kind.value)
        domain_question_mode = (
            domain.TelemetryQuestionMode(event.question_mode.value)
            if event.question_mode is not None
            else None
        )

        breakdown = domain.classify_block_telemetry(
            block_kind=domain_block_kind,
            question_mode=domain_question_mode,
            duration_minutes=duration,
        )

        await repo.upsert_daily_telemetry(
            session,
            id=domain.DailyTelemetryId(uuid7()),
            student_id=student_id,
            date=date,
            catalog_id=catalog_id,
            planned_minutes=0,
            actual_minutes=duration,
            unplanned_minutes=0,
            study_minutes=breakdown.study_minutes,
            review_minutes=breakdown.review_minutes,
            video_minutes=breakdown.video_minutes,
            timed_question_minutes=breakdown.timed_question_minutes,
            practice_question_minutes=breakdown.practice_question_minutes,
            educational_question_minutes=breakdown.educational_question_minutes,
            exam_question_minutes=breakdown.exam_question_minutes,
            review_question_minutes=breakdown.review_question_minutes,
            question_blocks_executed_count=breakdown.question_blocks_executed_count,
        )

        prescription_type = domain.resolve_credited_prescription_type(
            block_kind=domain_block_kind,
            question_mode=domain_question_mode,
        )

        if prescription_type is not None:
            # Resolve parent SUBJECT for Shared Compliance Credit across SECTION & SUBJECT
            raw_cat_uuid = UUID(str(catalog_id))
            details_map = await catalog_lookup.get_catalog_details_batch(
                session, frozenset({raw_cat_uuid})
            )
            det = details_map.get(raw_cat_uuid)
            target_catalog_ids: frozenset[domain.CatalogId] = (
                frozenset({catalog_id, domain.CatalogId(det.subject_id)})
                if det is not None
                else frozenset({catalog_id})
            )

            ledger = await repo.get_habit_ledger(
                session,
                student_id=student_id,
                catalog_ids=target_catalog_ids,
            )
            if ledger.increment_prescription_progress(
                target_catalog_ids=target_catalog_ids,
                minutes=duration,
                at=event.occurred_at,
                prescription_type=prescription_type,
            ):
                await repo.save_habit_ledger(session, ledger=ledger)


@register_handler(StudySessionCompleted)
async def handle_study_session_completed(
    event: StudySessionCompleted,
    context: EventHandlerContext,
) -> None:
    if (event.plan_block_id is not None) or (event.started_at is None):
        return

    duration = max(0, int((event.completed_at - event.started_at).total_seconds() / 60))
    if duration <= 0:
        return

    handler_name = "insight.handle_study_session_completed"
    date = event.completed_at.astimezone(domain.TEHRAN).date()
    student_id = domain.UserId(event.user_id)
    catalog_id = (
        domain.CatalogId(event.catalog_id) if event.catalog_id is not None else None
    )

    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.upsert_daily_telemetry(
            session,
            id=domain.DailyTelemetryId(uuid7()),
            student_id=student_id,
            date=date,
            catalog_id=catalog_id,
            planned_minutes=0,
            actual_minutes=duration,
            unplanned_minutes=duration,
            study_minutes=duration,
        )


@register_handler(QuestionReportSubmitted)
async def handle_question_report_submitted(
    event: QuestionReportSubmitted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_question_report_submitted"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.upsert_block_question_result(
            session,
            block_id=domain.PlanBlockId(event.block_id),
            student_id=domain.UserId(event.student_id),
            date=event.plan_date,
            catalog_id=domain.CatalogId(event.catalog_id),
            question_mode=domain.TelemetryQuestionMode(event.question_mode.value),
            attempted_count=event.actual_question_count,
            correct_count=event.correct_question_count,
            wrong_count=event.wrong_question_count,
            unanswered_count=event.unanswered_question_count,
        )


@register_handler(ExamAnalysisCompleted)
async def handle_exam_analysis_completed(
    event: ExamAnalysisCompleted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_exam_analysis_completed"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        subjects_data = domain.normalize_exam_subjects(event.subjects)

        await repo.record_completed_exam(
            session,
            exam_analysis_id=domain.ExamAnalysisId(event.exam_analysis_id),
            student_id=domain.UserId(event.student_id),
            scheduled_exam_id=domain.ScheduledExamId(event.scheduled_exam_id),
            provider=domain.InsightExamProvider(event.provider.value),
            curriculum_id=domain.CurriculumId(event.curriculum_id),
            exam_season_id=domain.ExamSeasonId(event.exam_season_id),
            exam_title=event.exam_title,
            exam_date=event.exam_date,
            subjects=subjects_data,
        )
