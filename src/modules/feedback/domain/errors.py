from src.shared.const import DomainError


class FeedbackError(DomainError):
    default_message = "invalid feedback"


class InvalidFeedback(FeedbackError):
    default_message = "feedback data is invalid"
