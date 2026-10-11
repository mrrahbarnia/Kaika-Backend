from src.shared.const import DomainError


class InvalidCounselorRelation(DomainError):
    default_message = "invalid counselor relation"


class StudentAlreadyAssigned(DomainError):
    default_message = "student is already assigned to a counselor"


class PendingInvitationAlreadyExists(DomainError):
    default_message = "a pending invitation already exists"


class InvitationNotFound(DomainError):
    default_message = "student invitation not found"


class InvitationDecisionNotAllowed(DomainError):
    default_message = "student invitation cannot be decided"
