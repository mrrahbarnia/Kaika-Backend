from collections.abc import Awaitable, Callable

from src.shared.const import DomainEvent

EventHandler = Callable[[DomainEvent], Awaitable[None]]
