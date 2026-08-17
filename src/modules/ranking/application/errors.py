class RankingApplicationError(Exception):
    pass


class RankingRoomNotFound(RankingApplicationError):
    pass


class LeaderboardNotFound(RankingApplicationError):
    pass


class RankingAccessDenied(RankingApplicationError):
    pass
