from src.shared.const import DomainError


class InvalidRoomConfiguration(DomainError):
    default_message = "invalid room configuration"


class RoomNotActive(DomainError):
    default_message = "study room is not active"


class RoomCapacityReached(DomainError):
    default_message = "study room capacity has been reached"


class RoomCapacityBelowMembership(DomainError):
    default_message = "room capacity cannot be lower than active membership"


class InvitationCodeRequired(DomainError):
    default_message = "invitation code is required"


class InvalidInvitationCode(DomainError):
    default_message = "invalid invitation code"


class AlreadyRoomMember(DomainError):
    default_message = "user is already a room member"


class JoinRequestAlreadyExists(DomainError):
    default_message = "a join request already exists"


class JoinRequestNotFound(DomainError):
    default_message = "join request not found"


class JoinApprovalNotAllowed(DomainError):
    default_message = "join approval is not allowed"


class OwnershipTransferRequired(DomainError):
    default_message = "room ownership must be transferred first"


class MemberNotFound(DomainError):
    default_message = "room member not found"


class InvalidRoleChange(DomainError):
    default_message = "invalid room role change"


class RoomOwnerRequired(DomainError):
    default_message = "room owner permission is required"


class RoomModeratorRequired(DomainError):
    default_message = "room moderator permission is required"


class MemberRemovalNotAllowed(DomainError):
    default_message = "room member cannot be removed"


class SessionNotAllowed(DomainError):
    default_message = "study session is not allowed"


class SessionAlreadyCompleted(DomainError):
    default_message = "study session is already completed"


class InvalidSessionReflection(DomainError):
    default_message = "invalid study session reflection"


class SessionReflectionAlreadySubmitted(DomainError):
    default_message = "study session reflection is already submitted"


class SessionReflectionAlreadyAnswered(DomainError):
    default_message = "study session reflection is already answered"
