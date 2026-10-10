from src.modules.events import EventHandlerContext, register_handler
from src.modules.identity.domain import StudentProfileChanged

from .. import domain
from ..infra import CounselorRelationRepository
from .services import StudentProfileProjectionService


def _service(context: EventHandlerContext) -> StudentProfileProjectionService:
    return StudentProfileProjectionService(
        repo=CounselorRelationRepository(),
        session_maker=context.session_maker,
    )


@register_handler(StudentProfileChanged)
async def project_student_profile_changed(
    event: StudentProfileChanged, context: EventHandlerContext
) -> None:
    await _service(context).project_changed_profile(
        event_id=event.event_id,
        student_id=domain.StudentId(event.user_id),
        first_name=event.first_name,
        last_name=event.last_name,
        curriculum_id=domain.CurriculumId(event.curriculum_id),
        occurred_at=event.occurred_at,
    )
