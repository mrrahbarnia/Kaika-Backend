from src.modules.counselor_relations.domain import CounselorRelationDisconnected
from src.modules.events import (
    EventHandlerContext,
    OutboxWriter,
    register_event,
    register_handler,
)
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.study.domain import StudySessionCompleted

from .. import domain
from ..infra import StudyPlanRepo

for event_class in (
    domain.StudyPlanCreated,
    domain.StudyPlanRevised,
    domain.StudyPlanDeleted,
    domain.StudyBlockSessionCompleted,
    domain.QuestionReportSubmitted,
):
    register_event(event_class)


@register_handler(CounselorRelationDisconnected)
async def handle_counselor_relation_disconnected(
    event: CounselorRelationDisconnected,
    context: EventHandlerContext,
) -> None:
    tehran_date = event.occurred_at.astimezone(domain.TEHRAN).date()
    async with context.session_maker.begin() as session:
        repo = StudyPlanRepo()
        await repo.delete_future_counselor_plans(
            session,
            student_id=domain.StudentId(event.student_id),
            creator_id=domain.CreatorId(event.counselor_id),
            cutoff_date=tehran_date,
            created_before_or_at=event.occurred_at,
        )


@register_handler(StudySessionCompleted)
async def handle_study_session_completed(
    event: StudySessionCompleted,
    context: EventHandlerContext,
) -> None:
    if (event.plan_block_id is None) or (event.started_at is None):
        return

    duration_minutes = max(
        0, int((event.completed_at - event.started_at).total_seconds() / 60)
    )
    if duration_minutes <= 0:
        return

    block_id = domain.PlanBlockId(event.plan_block_id)
    session_id = domain.SessionId(event.session_id)

    async with context.session_maker.begin() as session:
        repo = StudyPlanRepo()
        info = await repo.get_block_execution_info(session, block_id)
        if info is None:
            return

        outbox = OutboxWriter(PostgresEventRepo())
        block_event = domain.StudyBlockSessionCompleted(
            session_id=session_id,
            plan_id=info.plan_id,
            block_id=block_id,
            student_id=info.student_id,
            plan_date=info.plan_date,
            catalog_id=info.catalog_id,
            block_kind=info.block_kind,
            duration_minutes=duration_minutes,
            question_mode=info.question_mode,
            occurred_at=event.completed_at,
        )
        await outbox.write(session=session, events=[block_event], schema_version=1)
