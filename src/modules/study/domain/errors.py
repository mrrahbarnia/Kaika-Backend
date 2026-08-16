from src.shared.const import DomainError


class InvalidRoomConfiguration(DomainError):
    pass


class RoomNotActive(DomainError):
    pass


class RoomCapacityReached(DomainError):
    pass


class InvitationCodeRequired(DomainError):
    pass


class InvalidInvitationCode(DomainError):
    pass


class AlreadyRoomMember(DomainError):
    pass


class JoinRequestAlreadyExists(DomainError):
    pass


class JoinRequestNotFound(DomainError):
    pass


class JoinApprovalNotAllowed(DomainError):
    pass


class OwnershipTransferRequired(DomainError):
    pass


class MemberNotFound(DomainError):
    pass


class InvalidRoleChange(DomainError):
    pass


class SessionNotAllowed(DomainError):
    pass


class SessionAlreadyCompleted(DomainError):
    pass


class InvalidContributionAmount(DomainError):
    pass


class MissingLevelRequirement(DomainError):
    pass


class StudyRoomNotFound(DomainError):
    pass


class StudySessionNotFound(DomainError):
    pass


class StudyAccessDenied(DomainError):
    pass
