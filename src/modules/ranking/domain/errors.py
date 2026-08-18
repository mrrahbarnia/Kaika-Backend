from src.shared.const import DomainError


class RankingError(DomainError):
    default_message = "ranking rule violated"


class InvalidRankingTimestamp(RankingError):
    default_message = "invalid ranking timestamp"
