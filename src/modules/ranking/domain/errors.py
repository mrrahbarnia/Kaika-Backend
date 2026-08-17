from src.shared.const import DomainError


class RankingError(DomainError):
    pass


class InvalidRankingTimestamp(RankingError):
    pass
