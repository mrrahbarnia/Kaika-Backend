from src.modules.events import register_event

from .. import domain

for event_class in (
    domain.RoomAdminAssigned,
    domain.RoomAdminRemoved,
    domain.RoomOwnershipTransferred,
    domain.StudyRoomArchived,
    domain.StudyRoomConfigurationUpdated,
    domain.StudyRoomCreated,
    domain.StudyRoomJoinRequested,
    domain.StudyRoomJoinRequestRejected,
    domain.StudyRoomSoftDeleted,
    domain.StudySessionCompleted,
    domain.StudySessionStarted,
    domain.UserJoinedStudyRoom,
    domain.UserLeftStudyRoom,
    domain.UserRemovedFromStudyRoom,
):
    register_event(event_class)
