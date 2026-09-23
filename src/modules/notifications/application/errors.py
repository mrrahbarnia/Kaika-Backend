from src.shared.const import MessageError


class NotificationsApplicationError(MessageError):
    default_message = "notification operation failed"


class NotificationNotFound(NotificationsApplicationError):
    default_message = "notification not found"


class CampaignNotFound(NotificationsApplicationError):
    default_message = "notification campaign not found"


class NotificationsAccessDenied(NotificationsApplicationError):
    default_message = "notification access denied"


class ActionableNotificationNotFound(NotificationsApplicationError):
    default_message = "actionable notification could not be finalized"
