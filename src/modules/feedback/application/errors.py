from src.shared.const import MessageError


class FeedbackApplicationError(MessageError):
    default_message = "feedback operation failed"


class FeedbackAccessDenied(FeedbackApplicationError):
    default_message = "feedback access denied"
