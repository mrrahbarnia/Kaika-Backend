class GamificationError(Exception):
    pass


class InvalidGamificationState(GamificationError):
    pass


class PlannedRestNotAllowed(GamificationError):
    pass


class RecoveryChallengeNotFound(GamificationError):
    pass


class RecoveryChallengeNotAllowed(GamificationError):
    pass

