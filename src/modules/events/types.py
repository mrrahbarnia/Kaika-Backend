from enum import StrEnum, auto
from typing import NewType

EventId = NewType("EventId", int)
DeliveryId = NewType("DeliveryId", int)


class EventPreparationStatus(StrEnum):
    PENDING = auto()
    PREPARED = auto()
    DEAD_LETTERED = auto()


class EventHandlerDeliveryStatus(StrEnum):
    PENDING = auto()
    PROCESSING = auto()
    RETRY = auto()
    COMPLETED = auto()
    DEAD_LETTERED = auto()
