from src.modules.events import EventHandlerContext, register_handler
from src.modules.gamification.domain import StreakAdvanced
from src.modules.study.domain import (
    StudyRoomArchived,
    StudyRoomCreated,
    StudyRoomSoftDeleted,
    StudySessionCompleted,
    UserJoinedStudyRoom,
    UserLeftStudyRoom,
    UserRemovedFromStudyRoom,
)

from .. import domain
from ..infra import PostgresRankingRepository
from .services import RankingProjectionService


def _service(context: EventHandlerContext) -> RankingProjectionService:
    return RankingProjectionService(
        repo=PostgresRankingRepository(), session_maker=context.session_maker
    )


@register_handler(StudyRoomCreated)
async def project_room_created(
    event: StudyRoomCreated, context: EventHandlerContext
) -> None:
    await _service(context).project_room_created(
        event_id=event.event_id,
        room_id=domain.RoomId(event.room_id),
        owner_id=domain.UserId(event.owner_id),
        occurred_at=event.occurred_at,
    )


@register_handler(StudyRoomArchived)
async def project_room_archived(
    event: StudyRoomArchived, context: EventHandlerContext
) -> None:
    await _service(context).project_room_lifecycle(
        event_id=event.event_id,
        room_id=domain.RoomId(event.room_id),
        status=domain.RankingRoomStatus.ARCHIVED,
        occurred_at=event.occurred_at,
    )


@register_handler(StudyRoomSoftDeleted)
async def project_room_soft_deleted(
    event: StudyRoomSoftDeleted, context: EventHandlerContext
) -> None:
    await _service(context).project_room_lifecycle(
        event_id=event.event_id,
        room_id=domain.RoomId(event.room_id),
        status=domain.RankingRoomStatus.SOFT_DELETED,
        occurred_at=event.occurred_at,
    )


@register_handler(UserJoinedStudyRoom)
async def project_member_joined(
    event: UserJoinedStudyRoom, context: EventHandlerContext
) -> None:
    await _service(context).project_membership(
        event_id=event.event_id,
        room_id=domain.RoomId(event.room_id),
        user_id=domain.UserId(event.user_id),
        status=domain.RankingMembershipStatus.ACTIVE,
        occurred_at=event.occurred_at,
    )


@register_handler(UserLeftStudyRoom)
async def project_member_left(
    event: UserLeftStudyRoom, context: EventHandlerContext
) -> None:
    await _service(context).project_membership(
        event_id=event.event_id,
        room_id=domain.RoomId(event.room_id),
        user_id=domain.UserId(event.user_id),
        status=domain.RankingMembershipStatus.LEFT,
        occurred_at=event.occurred_at,
    )


@register_handler(UserRemovedFromStudyRoom)
async def project_member_removed(
    event: UserRemovedFromStudyRoom, context: EventHandlerContext
) -> None:
    await _service(context).project_membership(
        event_id=event.event_id,
        room_id=domain.RoomId(event.room_id),
        user_id=domain.UserId(event.user_id),
        status=domain.RankingMembershipStatus.LEFT,
        occurred_at=event.occurred_at,
    )


@register_handler(StudySessionCompleted)
async def project_study_session_completed(
    event: StudySessionCompleted, context: EventHandlerContext
) -> None:
    await _service(context).project_study_session(
        event_id=event.event_id,
        session_id=domain.SessionId(event.session_id),
        room_id=domain.RoomId(event.room_id),
        user_id=domain.UserId(event.user_id),
        started_at=event.started_at,
        completed_at=event.completed_at,
    )


@register_handler(StreakAdvanced)
async def project_streak_advanced(
    event: StreakAdvanced, context: EventHandlerContext
) -> None:
    await _service(context).project_streak_advanced(
        event_id=event.event_id,
        user_id=domain.UserId(event.user_id),
        activity_date=event.day,
        streak_days=event.streak_days,
    )
