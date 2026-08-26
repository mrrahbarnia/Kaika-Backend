from src.modules.counselor_relations.domain import (
    CounselorInvitationAccepted,
    CounselorInvitationRejected,
    StudentInvitedByCounselor,
)
from src.modules.events import EventHandlerContext, register_handler
from src.modules.gamification.domain import AchievementEarned, FrozenDaysRefilled

from .. import domain
from ..infra import NotificationRepository
from .services import AutomatedNotificationService


def _service() -> AutomatedNotificationService:
    return AutomatedNotificationService(repo=NotificationRepository())


@register_handler(AchievementEarned)
async def notify_achievement_earned(
    event: AchievementEarned, context: EventHandlerContext
) -> None:
    rendered = domain.achievement_earned(
        code=event.achievement_code.value, level=event.achievement_level
    )
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.user_id),
            kind=domain.NotificationKind.ACHIEVEMENT_EARNED,
            rendered=rendered,
            published_at=event.occurred_at,
        )


@register_handler(FrozenDaysRefilled)
async def notify_frozen_days_refilled(
    event: FrozenDaysRefilled, context: EventHandlerContext
) -> None:
    rendered = domain.frozen_days_refilled(frozen_days=event.frozen_days)
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.user_id),
            kind=domain.NotificationKind.FROZEN_DAYS_REFILLED,
            rendered=rendered,
            published_at=event.occurred_at,
        )


@register_handler(StudentInvitedByCounselor)
async def notify_counselor_invitation_received(
    event: StudentInvitedByCounselor, context: EventHandlerContext
) -> None:
    rendered = domain.counselor_invitation_received(
        invitation_id=str(event.invitation_id), counselor_id=str(event.counselor_id)
    )
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.student_id),
            kind=domain.NotificationKind.COUNSELOR_INVITATION_RECEIVED,
            rendered=rendered,
            published_at=event.occurred_at,
        )


@register_handler(CounselorInvitationAccepted)
async def notify_counselor_invitation_accepted(
    event: CounselorInvitationAccepted, context: EventHandlerContext
) -> None:
    await _notify_counselor_answer(event, context, decision="accepted")


@register_handler(CounselorInvitationRejected)
async def notify_counselor_invitation_rejected(
    event: CounselorInvitationRejected, context: EventHandlerContext
) -> None:
    await _notify_counselor_answer(event, context, decision="rejected")


async def _notify_counselor_answer(
    event: CounselorInvitationAccepted | CounselorInvitationRejected,
    context: EventHandlerContext,
    *,
    decision: str,
) -> None:
    rendered = domain.counselor_invitation_answered(
        invitation_id=str(event.invitation_id),
        student_id=str(event.student_id),
        decision=decision,
    )
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.counselor_id),
            kind=domain.NotificationKind.COUNSELOR_INVITATION_ANSWERED,
            rendered=rendered,
            published_at=event.occurred_at,
        )
