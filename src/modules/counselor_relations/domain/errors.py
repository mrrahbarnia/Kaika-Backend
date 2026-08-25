from src.shared.const import DomainError


class InvalidCounselorRelation(DomainError):
    default_message = "invalid counselor relation"


class StudentAlreadyAssigned(DomainError):
    default_message = "student is already assigned to a counselor"


class PendingInvitationAlreadyExists(DomainError):
    default_message = "a pending invitation already exists"


class InvitationNotFound(DomainError):
    default_message = "counselor invitation not found"


class InvitationDecisionNotAllowed(DomainError):
    default_message = "counselor invitation cannot be decided"
