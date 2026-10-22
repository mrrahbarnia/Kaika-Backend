from src.shared.const import DomainError


class GamificationError(DomainError):
    default_message = "gamification rule violated"


class InvalidGamificationState(GamificationError):
    default_message = "invalid gamification state"


class RoleActionNotAllowed(GamificationError):
    default_message = "action is not allowed for this user role"


class CounselorStreakNotAvailable(GamificationError):
    default_message = "streak information is only available for students"


class InvalidDateRange(GamificationError):
    default_message = "date range must not exceed 31 days and from_date must be before or equal to to_date"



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
