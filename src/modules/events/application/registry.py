import inspect
from collections.abc import Awaitable, Callable
from dataclasses import is_dataclass
from typing import Any, TypeVar, cast, get_type_hints

from src.shared.const import DomainEvent

from .context import EventHandlerContext
from .errors import EventRegistryError, UnknownEventType, UnsupportedEventVersion
from .messages import RegisteredHandler
from .registry_types import EventHandler

EventT = TypeVar("EventT", bound=DomainEvent)
TypedEventHandler = Callable[[EventT, EventHandlerContext], Awaitable[None]]


def event_type_for(event_cls: type[DomainEvent]) -> str:
    return f"{event_cls.__module__}:{event_cls.__qualname__}"


def handler_name_for(handler: Callable[..., object]) -> str:
    return f"{handler.__module__}:{handler.__qualname__}"  # ty: ignore[missing-attribute]


class EventRegistry:
    def __init__(self) -> None:
        # Mapping (event_type, schema_version) → Python event class
        # For example:
        # ("src.modules.study.domain.events:UserJoinedStudyRoom", 1) → UserJoinedStudyRoom
        self._event_classes: dict[tuple[str, int], type[DomainEvent]] = {}
        # Mapping
        self._handlers: dict[tuple[str, int], list[RegisteredHandler]] = {}

    def event(self, event_cls: type[DomainEvent], *, schema_version: int = 1) -> None:
        self._validate_event_class(event_cls)
        self._validate_version(schema_version)
        key = (event_type_for(event_cls), schema_version)
        existing = self._event_classes.get(key)
        if existing is not None and existing is not event_cls:
            raise EventRegistryError(f"event contract {key[0]!r} is already registered")
        self._event_classes[key] = event_cls

    def handler(
        self,
        event_cls: type[EventT],
        *,
        schema_version: int = 1,
    ) -> Callable[[TypedEventHandler[EventT]], TypedEventHandler[EventT]]:
        self._validate_event_class(event_cls)
        self._validate_version(schema_version)

        def decorator(
            callback: TypedEventHandler[EventT],
        ) -> TypedEventHandler[EventT]:
            self._validate_handler(callback, event_cls)
            event_type = event_type_for(event_cls)
            handler_name = handler_name_for(callback)
            key = (event_type, schema_version)

            # Duplicate detection
            if any(
                item.handler_name == handler_name
                for item in self._handlers.get(key, [])
            ):
                raise EventRegistryError(
                    f"handler {handler_name!r} is already registered for {event_type!r}"
                )

            self.event(event_cls, schema_version=schema_version)
            registered = RegisteredHandler(
                event_cls=event_cls,
                event_type=event_type,
                schema_version=schema_version,
                handler_name=handler_name,
                callback=cast(EventHandler, callback),
            )
            self._handlers.setdefault(key, []).append(registered)
            return callback

        return decorator

    def register_alias(
        self,
        alias: str,
        event_cls: type[DomainEvent],
        *,
        schema_version: int = 1,
    ) -> None:
        self._validate_event_class(event_cls)
        self._validate_version(schema_version)
        key = (alias, schema_version)
        existing = self._event_classes.get(key)
        if (existing is not None) and (existing is not event_cls):
            raise EventRegistryError(f"event alias {alias!r} is already registered")
        self._event_classes[key] = event_cls

    # Resolving event type class from the string type of event type
    def event_class(self, event_type: str, schema_version: int) -> type[DomainEvent]:
        event_cls = self._event_classes.get((event_type, schema_version))
        if event_cls is not None:
            return event_cls

        if any(key[0] == event_type for key in self._event_classes):
            raise UnsupportedEventVersion(
                f"unsupported schema version {schema_version} for {event_type!r}"
            )
        raise UnknownEventType(event_type)

    # Resolving all handlers of an event type
    def handlers_for(
        self, event_type: str, schema_version: int
    ) -> tuple[RegisteredHandler, ...]:
        canonical_cls = self.event_class(event_type, schema_version)
        canonical_key = (event_type_for(canonical_cls), schema_version)
        return tuple(self._handlers.get(canonical_key, ()))

    # Resolving one particular handler
    def handler_by_name(
        self, event_type: str, schema_version: int, handler_name: str
    ) -> RegisteredHandler:
        for registered in self.handlers_for(event_type, schema_version):
            if registered.handler_name == handler_name:
                return registered

        raise EventRegistryError(
            f"handler {handler_name!r} is not registered for {event_type!r}"
        )

    @staticmethod
    def _validate_event_class(event_cls: Any) -> None:
        if (not issubclass(event_cls, DomainEvent)) or (not is_dataclass(event_cls)):
            raise EventRegistryError("event classes must be DomainEvent dataclasses")

    @staticmethod
    def _validate_version(schema_version: int) -> None:
        if schema_version < 1:
            raise EventRegistryError("schema_version must be positive")

    @staticmethod
    def _validate_handler(
        callback: TypedEventHandler[EventT], event_cls: type[EventT]
    ) -> None:
        if not inspect.iscoroutinefunction(callback):
            raise EventRegistryError("event handlers must be async functions")

        parameters = list(inspect.signature(callback).parameters.values())
        if len(parameters) != 2:
            raise EventRegistryError(
                "event handlers must accept exactly two arguments: event and context"
            )

        try:
            hints = get_type_hints(callback)
        except (NameError, TypeError) as error:
            raise EventRegistryError(
                "handler annotations could not be resolved"
            ) from error

        event_annotation = hints.get(parameters[0].name)
        if event_annotation is not event_cls:
            raise EventRegistryError(
                "the handler argument annotation must match its registered event class"
            )

        context_annotation = hints.get(parameters[1].name)
        if context_annotation is not EventHandlerContext:
            raise EventRegistryError(
                "the handler context annotation must be EventHandlerContext"
            )

        if hints.get("return") not in (None, type(None)):
            raise EventRegistryError("event handlers must declare a None return type")


# Default global registery
DEFAULT_REGISTRY = EventRegistry()


def register_handler(
    event_cls: type[EventT],
) -> Callable[[TypedEventHandler[EventT]], TypedEventHandler[EventT]]:
    return DEFAULT_REGISTRY.handler(event_cls)


def register_event(event_cls: type[DomainEvent], *, schema_version: int = 1) -> None:
    DEFAULT_REGISTRY.event(event_cls, schema_version=schema_version)


def register_event_alias(
    alias: str,
    event_cls: type[DomainEvent],
    *,
    schema_version: int = 1,
) -> None:
    DEFAULT_REGISTRY.register_alias(alias, event_cls, schema_version=schema_version)
