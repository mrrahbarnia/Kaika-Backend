from src.shared.const import DomainError


class NotificationError(DomainError):
    default_message = "invalid notification"


class InvalidNotification(NotificationError):
    default_message = "notification data is invalid"


class InvalidCampaignState(NotificationError):
    default_message = "notification campaign state is invalid"
