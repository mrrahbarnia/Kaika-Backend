from src.modules.counselor_relations.domain import CounselorRelationDisconnected
from src.modules.events import EventHandlerContext, register_handler

from .. import domain
from ..infra import StudyPlanRepo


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

