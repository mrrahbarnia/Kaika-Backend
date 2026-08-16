from collections.abc import Awaitable, Callable

from src.shared.const import DomainEvent

from .context import EventHandlerContext

EventHandler = Callable[[DomainEvent, EventHandlerContext], Awaitable[None]]
