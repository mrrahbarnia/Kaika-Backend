from src.shared.const import DomainError


class GamificationError(DomainError):
    default_message = "gamification rule violated"


class InvalidGamificationState(GamificationError):
    default_message = "invalid gamification state"


class RoleActionNotAllowed(GamificationError):
    default_message = "action is not allowed for this user role"



# [v2] Rest & Recovery for streak - disabled for MVP
# class PlannedRestNotAllowed(GamificationError):
#     default_message = "planned rest is not allowed"
#
#
# class RecoveryChallengeNotFound(GamificationError):
#     default_message = "recovery challenge not found"
#
#
# class RecoveryChallengeNotAllowed(GamificationError):
#     default_message = "recovery challenge action is not allowed"
