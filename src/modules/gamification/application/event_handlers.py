from src.core.config import ENVS
from src.modules.counselor_relations.domain import (
    CounselorRelationDisconnected,
    StudentInvitationAccepted,
)
from src.modules.events import (
    EventHandlerContext,
    OutboxWriter,
    register_event,
    register_handler,
)
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis.domain import ExamAnalysisCompleted
from src.modules.identity.domain import (
    InvitedUserActivated,
    UserActivated,
)
from src.modules.identity.domain import (
    PlatformRole as IdentityRole,
)
from src.modules.study.domain import StudySessionCompleted

from .. import domain
from ..infra import PostgresGamificationRepository
from .services import GamificationService

for event_class in (
    domain.AchievementEarned,
    domain.FrozenDayConsumed,
    domain.FrozenDaysRefilled,
    # [v2] domain.PlannedRestScheduled,
    domain.StreakAdvanced,
    # [v2] domain.StreakRecovered,
    # [v2] domain.StreakRecoveryAccepted,
    # [v2] domain.StreakRecoveryExpired,
    # [v2] domain.StreakRecoveryOffered,
    domain.UserLeveledUp,
    domain.XPGranted,
):
    register_event(event_class)


def _service(context: EventHandlerContext) -> GamificationService:
    settings = ENVS.GAMIFICATION
    return GamificationService(
        repo=PostgresGamificationRepository(),
        session_maker=context.session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_frozen_days=settings.MAX_FROZEN_DAYS,
        daily_study_minutes=settings.DAILY_STUDY_MINUTES,
        xp_half_units_per_minute=settings.xp_half_units_per_minute,
        max_xp_session_minutes=settings.MAX_XP_SESSION_MINUTES,
        exam_analysis_xp=settings.EXAM_ANALYSIS_XP,
        # [v2] rest_max_days=settings.REST_MAX_DAYS,
        # [v2] rest_lead_hours=settings.REST_LEAD_HOURS,
        # [v2] rest_cooldown_days=settings.REST_COOLDOWN_DAYS,
        finalization_grace_minutes=settings.FINALIZATION_GRACE_MINUTES,
    )


@register_handler(UserActivated)
async def create_profile_on_user_activated(
    event: UserActivated, context: EventHandlerContext
) -> None:
    role = (
        domain.GamificationRole.COUNSELOR
        if event.role in (IdentityRole.COUNSELOR, IdentityRole.ADMIN)
        else domain.GamificationRole.STUDENT
    )
    await _service(context).process_user_activated(
        event_id=event.event_id,
        user_id=domain.UserId(event.user_id),
        role=role,
        occurred_at=event.occurred_at,
    )


@register_handler(StudentInvitationAccepted)
async def process_student_invitation_accepted(
    event: StudentInvitationAccepted, context: EventHandlerContext
) -> None:
    await _service(context).process_student_invitation_accepted(
        event_id=event.event_id,
        counselor_id=domain.UserId(event.counselor_id),
        student_id=domain.UserId(event.student_id),
        occurred_at=event.occurred_at,
    )


@register_handler(CounselorRelationDisconnected)
async def process_counselor_relation_disconnected(
    event: CounselorRelationDisconnected, context: EventHandlerContext
) -> None:
    await _service(context).process_counselor_relation_disconnected(
        event_id=event.event_id,
        counselor_id=domain.UserId(event.counselor_id),
        student_id=domain.UserId(event.student_id),
        occurred_at=event.occurred_at,
    )


@register_handler(InvitedUserActivated)
async def process_invited_user_activated(
    event: InvitedUserActivated, context: EventHandlerContext
) -> None:
    await _service(context).process_invited_user_activated(
        event_id=event.event_id,
        inviter_user_id=domain.UserId(event.inviter_user_id),
        invitee_user_id=domain.UserId(event.invitee_user_id),
        occurred_at=event.occurred_at,
    )


@register_handler(StudySessionCompleted)
async def process_study_session_completed(
    event: StudySessionCompleted, context: EventHandlerContext
) -> None:
    await _service(context).process_study_session(
        event_id=event.event_id,
        session_id=domain.SessionId(event.session_id),
        user_id=domain.UserId(event.user_id),
        started_at=event.started_at,
        completed_at=event.completed_at,
    )


@register_handler(ExamAnalysisCompleted)
async def process_exam_analysis_completed(
    event: ExamAnalysisCompleted, context: EventHandlerContext
) -> None:
    await _service(context).process_exam_analysis_completed(
        event_id=event.event_id,
        exam_analysis_id=event.exam_analysis_id,
        student_id=domain.UserId(event.student_id),
        occurred_at=event.occurred_at,
    )
