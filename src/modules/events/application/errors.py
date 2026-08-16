class EventRegistryError(Exception):
    pass


class EventSerializationError(Exception):
    pass


class UnknownEventType(EventRegistryError):
    pass


class UnsupportedEventVersion(EventRegistryError):
    pass
