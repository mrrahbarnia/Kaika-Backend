from .context import EventHandlerContext
from .messages import OutboxRecord
from .registry import EventRegistry
from .serialization import deserialize_envelope, deserialize_event


class EventBus:
    def __init__(
        self,
        registry: EventRegistry,
        handler_context: EventHandlerContext,
    ) -> None:
        self._registry = registry
        self._handler_context = handler_context

    # This function returns for example something like this
    # (
    #     "src.modules.gamification.application.event_handlers:award_xp",
    #     "src.modules.ranking.application.event_handlers:update_ranking",
    #     "src.modules.notifications.application.event_handlers:notify_user",
    # )
    def handler_names_for(self, event: OutboxRecord) -> tuple[str, ...]:
        _, schema_version, _ = deserialize_envelope(event.payload)
        return tuple(
            item.handler_name
            for item in self._registry.handlers_for(event.event_type, schema_version)
        )

    async def dispatch_to(self, event: OutboxRecord, handler_name: str) -> None:
        domain_event_id, schema_version, payload = deserialize_envelope(event.payload)

        registered = self._registry.handler_by_name(
            event.event_type,
            schema_version,
            handler_name,
        )

        typed_event = deserialize_event(
            event_cls=registered.event_cls,
            event_id=domain_event_id,
            occurred_at=event.occurred_at,
            payload=payload,
        )

        await registered.callback(typed_event, self._handler_context)
