from typing import Any, cast
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from src.shared.const import DomainEvent

from .errors import EventSerializationError

_DATA_KEY = "data"
_EVENT_ID_KEY = "event_id"
_SCHEMA_VERSION_KEY = "schema_version"


def serialize_event(event: DomainEvent) -> dict[str, Any]:
    adapter = TypeAdapter(type(event))
    payload = adapter.dump_python(
        event,
        mode="json",
        exclude={
            "event_id",
            "occurred_at",
        },
    )

    if not isinstance(payload, dict):
        raise EventSerializationError("domain events must serialize to an object")

    return cast(dict[str, Any], payload)


def serialize_envelope(event: DomainEvent, *, schema_version: int) -> dict[str, Any]:
    if schema_version < 1:
        raise EventSerializationError("schema_version must be positive")

    return {
        _EVENT_ID_KEY: str(event.event_id),
        _SCHEMA_VERSION_KEY: schema_version,
        _DATA_KEY: serialize_event(event),
    }


def deserialize_envelope(payload: dict[str, Any]) -> tuple[UUID, int, dict[str, Any]]:
    try:
        event_id = UUID(str(payload[_EVENT_ID_KEY]))
        schema_version = payload[_SCHEMA_VERSION_KEY]
        data = payload[_DATA_KEY]

    except (KeyError, TypeError, ValueError) as error:
        raise EventSerializationError("invalid event payload envelope") from error

    if not isinstance(schema_version, int) or isinstance(schema_version, bool):
        raise EventSerializationError("schema_version must be an integer")

    if schema_version < 1:
        raise EventSerializationError("schema_version must be positive")

    if not isinstance(data, dict):
        raise EventSerializationError("event data must be an object")

    return event_id, schema_version, cast(dict[str, Any], data)


def deserialize_event(
    *,
    event_cls: type[DomainEvent],
    event_id: UUID,
    occurred_at: object,
    payload: dict[str, Any],
) -> DomainEvent:
    payload["event_id"] = event_id
    payload["occurred_at"] = occurred_at

    try:
        return TypeAdapter(event_cls).validate_python(payload)
    except ValidationError as error:
        raise EventSerializationError(str(error)) from error
