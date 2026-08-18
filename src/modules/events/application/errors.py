from src.shared.const import MessageError


class EventRegistryError(MessageError):
    default_message = "event registry operation failed"


class EventSerializationError(MessageError):
    default_message = "event serialization failed"


class UnknownEventType(EventRegistryError):
    default_message = "unknown event type"


class UnsupportedEventVersion(EventRegistryError):
    default_message = "unsupported event version"
