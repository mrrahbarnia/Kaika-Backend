from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.counselor_relations.domain import (
    CounselorRelationDisconnected,
    StudentInvitationAccepted,
    StudentInvitationCancelled,
    StudentInvitationRejected,
    StudentInvitedCounselor,
)
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import EventHandlerContext, register_handler
from src.modules.exam_analysis.domain import ExamAnalysisCompleted
from src.modules.study.domain import (
    StudyRoomJoinRequested,
    StudyRoomJoinRequestRejected,
    UserJoinedStudyRoom,
    UserLeftStudyRoom,
    UserRemovedFromStudyRoom,
)

# from src.modules.gamification.domain import AchievementEarned, FrozenDaysRefilled
from .. import domain
from ..infra import NotificationRepository
from .services import AutomatedNotificationService


def _service() -> AutomatedNotificationService:
    return AutomatedNotificationService(repo=NotificationRepository())


def _counselor_lookup() -> CounselorAssignmentLookup:
    return PostgresCounselorAssignmentLookup()


# @register_handler(AchievementEarned)
# async def notify_achievement_earned(
#     event: AchievementEarned, context: EventHandlerContext
# ) -> None:
#     metadata: domain.NotificationMetadata = {
#         "achievement_code": event.achievement_code.value,
#         "achievement_level": event.achievement_level,
#     }
#     async with context.session_maker.begin() as session:
#         await _service().create(
#             session,
#             source_event_id=event.event_id,
#             recipient_id=domain.RecipientId(event.user_id),
#             kind=domain.NotificationKind.ACHIEVEMENT_EARNED,
#             metadata=metadata,
#             published_at=event.occurred_at,
#         )


# @register_handler(FrozenDaysRefilled)
# async def notify_frozen_days_refilled(
#     event: FrozenDaysRefilled, context: EventHandlerContext
# ) -> None:
#     metadata: domain.NotificationMetadata = {"frozen_days": event.frozen_days}
#     async with context.session_maker.begin() as session:
#         await _service().create(
#             session,
#             source_event_id=event.event_id,
#             recipient_id=domain.RecipientId(event.user_id),
#             kind=domain.NotificationKind.FROZEN_DAYS_REFILLED,
#             metadata=metadata,
#             published_at=event.occurred_at,
#         )


@register_handler(StudentInvitedCounselor)
async def notify_student_invitation_received(
    event: StudentInvitedCounselor, context: EventHandlerContext
) -> None:
    """
    This handler is responsible for sending notifications
    to a counselor when a student send him an invitation.
    """
    metadata: domain.NotificationMetadata = {
        "invitation_id": str(event.invitation_id),
        "student_id": str(event.student_id),
    }
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.counselor_id),
            kind=domain.NotificationKind.STUDENT_INVITATION_RECEIVED,
            metadata=metadata,
            published_at=event.occurred_at,
            action_entity_id=event.invitation_id,
        )


@register_handler(StudentInvitationAccepted)
async def notify_student_invitation_accepted(
    event: StudentInvitationAccepted, context: EventHandlerContext
) -> None:
    await _notify_student_answer(
        event, context, status=domain.NotificationActionStatus.ACCEPTED
    )


@register_handler(StudentInvitationRejected)
async def notify_student_invitation_rejected(
    event: StudentInvitationRejected, context: EventHandlerContext
) -> None:
    await _notify_student_answer(
        event, context, status=domain.NotificationActionStatus.REJECTED
    )


@register_handler(StudentInvitationCancelled)
async def finalize_student_invitation_cancellation(
    event: StudentInvitationCancelled, context: EventHandlerContext
) -> None:
    async with context.session_maker.begin() as session:
        await _service().finalize_actionable_notification(
            session,
            kind=domain.NotificationKind.STUDENT_INVITATION_RECEIVED,
            action_entity_id=event.invitation_id,
            status=domain.NotificationActionStatus.CANCELED,
            read_at=event.occurred_at,
        )


@register_handler(CounselorRelationDisconnected)
async def notify_counselor_relation_disconnected(
    event: CounselorRelationDisconnected, context: EventHandlerContext
) -> None:
    recipient_id = (
        event.counselor_id
        if event.disconnected_by == event.student_id
        else event.student_id
    )
    metadata: domain.NotificationMetadata = {
        "student_id": str(event.student_id),
        "counselor_id": str(event.counselor_id),
        "disconnected_by": str(event.disconnected_by),
    }
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(recipient_id),
            kind=domain.NotificationKind.COUNSELOR_RELATION_DISCONNECTED,
            metadata=metadata,
            published_at=event.occurred_at,
        )


async def _notify_student_answer(
    event: StudentInvitationAccepted | StudentInvitationRejected,
    context: EventHandlerContext,
    *,
    status: domain.NotificationActionStatus,
) -> None:
    metadata: domain.NotificationMetadata = {
        "invitation_id": str(event.invitation_id),
        "counselor_id": str(event.counselor_id),
        "decision": status.value,
    }
    async with context.session_maker.begin() as session:
        service = _service()
        await service.create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.student_id),
            kind=domain.NotificationKind.STUDENT_INVITATION_ANSWERED,
            metadata=metadata,
            published_at=event.occurred_at,
        )
        await service.finalize_actionable_notification(
            session,
            kind=domain.NotificationKind.STUDENT_INVITATION_RECEIVED,
            action_entity_id=event.invitation_id,
            status=status,
            read_at=event.occurred_at,
        )


@register_handler(StudyRoomJoinRequested)
async def notify_study_room_join_requested(
    event: StudyRoomJoinRequested, context: EventHandlerContext
) -> None:
    # First if statement is for backward compatibility
    if event.owner_id is None:
        return

    metadata: domain.NotificationMetadata = {
        "room_id": str(event.room_id),
        "request_id": str(event.request_id),
        "requester_id": str(event.user_id),
    }
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.owner_id),
            kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
            metadata=metadata,
            published_at=event.occurred_at,
            action_entity_id=event.request_id,
        )


@register_handler(UserJoinedStudyRoom)
async def notify_study_room_user_joined(
    event: UserJoinedStudyRoom, context: EventHandlerContext
) -> None:
    # This if statement check if room is private and the owner of room
    # accepted the request there is no need to send him a notification
    if event.request_id is None and (
        (event.owner_id is None) or (event.accepted_by == event.owner_id)
    ):
        return

    metadata: domain.NotificationMetadata = {
        "room_id": str(event.room_id),
        "user_id": str(event.user_id),
    }
    if event.accepted_by is not None:
        metadata["accepted_by"] = str(event.accepted_by)

    async with context.session_maker.begin() as session:
        service = _service()
        if event.request_id is not None:
            await service.finalize_actionable_notification(
                session,
                kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
                action_entity_id=event.request_id,
                status=domain.NotificationActionStatus.ACCEPTED,
                read_at=event.occurred_at,
            )

        if (event.owner_id is None) or (event.accepted_by == event.owner_id):
            return

        await service.create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.owner_id),
            kind=domain.NotificationKind.STUDY_ROOM_USER_JOINED,
            metadata=metadata,
            published_at=event.occurred_at,
        )


@register_handler(UserLeftStudyRoom)
async def notify_study_room_user_left(
    event: UserLeftStudyRoom, context: EventHandlerContext
) -> None:
    if (event.owner_id is None) or (event.user_id == event.owner_id):
        return

    metadata: domain.NotificationMetadata = {
        "room_id": str(event.room_id),
        "user_id": str(event.user_id),
    }
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.owner_id),
            kind=domain.NotificationKind.STUDY_ROOM_USER_LEFT,
            metadata=metadata,
            published_at=event.occurred_at,
        )


@register_handler(UserRemovedFromStudyRoom)
async def notify_study_room_user_removed_by_admin(
    event: UserRemovedFromStudyRoom, context: EventHandlerContext
) -> None:
    if (event.owner_id is None) or (event.removed_by == event.owner_id):
        return

    metadata: domain.NotificationMetadata = {
        "room_id": str(event.room_id),
        "user_id": str(event.user_id),
        "removed_by": str(event.removed_by),
    }
    async with context.session_maker.begin() as session:
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.owner_id),
            kind=domain.NotificationKind.STUDY_ROOM_USER_REMOVED_BY_ADMIN,
            metadata=metadata,
            published_at=event.occurred_at,
        )


@register_handler(StudyRoomJoinRequestRejected)
async def notify_study_room_join_request_rejected(
    event: StudyRoomJoinRequestRejected, context: EventHandlerContext
) -> None:
    requester_metadata: domain.NotificationMetadata = {
        "room_id": str(event.room_id),
        "request_id": str(event.request_id),
    }
    async with context.session_maker.begin() as session:
        service = _service()
        await service.create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.user_id),
            kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUEST_REJECTED,
            metadata=requester_metadata,
            published_at=event.occurred_at,
        )
        if event.owner_id is None:
            return

        await service.finalize_actionable_notification(
            session,
            kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
            action_entity_id=event.request_id,
            status=domain.NotificationActionStatus.REJECTED,
            read_at=event.occurred_at,
        )

        if event.rejected_by == event.owner_id:
            return

        owner_metadata: domain.NotificationMetadata = {
            "room_id": str(event.room_id),
            "request_id": str(event.request_id),
            "requester_id": str(event.user_id),
            "rejected_by": str(event.rejected_by),
        }
        await service.create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(event.owner_id),
            kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUEST_REJECTED_BY_ADMIN,
            metadata=owner_metadata,
            published_at=event.occurred_at,
        )


@register_handler(ExamAnalysisCompleted)
async def notify_exam_analysis_completed(
    event: ExamAnalysisCompleted, context: EventHandlerContext
) -> None:
    async with context.session_maker.begin() as session:
        counselor_lookup = _counselor_lookup()
        counselor_id = await counselor_lookup.find_counselor_for_student(
            session, student_id=event.student_id
        )
        if counselor_id is None:
            return

        metadata: domain.NotificationMetadata = {
            "exam_analysis_id": str(event.exam_analysis_id),
            "student_id": str(event.student_id),
        }
        await _service().create(
            session,
            source_event_id=event.event_id,
            recipient_id=domain.RecipientId(counselor_id),
            kind=domain.NotificationKind.EXAM_ANALYSIS_COMPLETED,
            metadata=metadata,
            published_at=event.occurred_at,
        )
