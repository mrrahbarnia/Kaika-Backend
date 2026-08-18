from src.shared.const import MessageError


class RankingApplicationError(MessageError):
    default_message = "ranking operation failed"


class RankingRoomNotFound(RankingApplicationError):
    default_message = "ranking room not found"


class LeaderboardNotFound(RankingApplicationError):
    default_message = "leaderboard not found"


class RankingAccessDenied(RankingApplicationError):
    default_message = "ranking access denied"
