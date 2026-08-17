from src.core.config import ENVS
from src.modules.events import EventHandlerContext, register_handler

from ..domain.events import CategoryArchived, CategoryCreated, CategoryRenamed
from ..infra.cache import RedisCategoryCache


async def _invalidate(context: EventHandlerContext) -> None:
    cache = RedisCategoryCache(
        redis=context.redis_client,
        ttl_seconds=ENVS.TAXONOMY.CACHE_TTL_SECONDS,
    )
    if not await cache.invalidate():
        raise RuntimeError("Taxonomy cache invalidation failed")


@register_handler(CategoryCreated)
async def invalidate_category_created_cache(
    event: CategoryCreated, context: EventHandlerContext
) -> None:
    del event
    await _invalidate(context)


@register_handler(CategoryRenamed)
async def invalidate_category_renamed_cache(
    event: CategoryRenamed, context: EventHandlerContext
) -> None:
    del event
    await _invalidate(context)


@register_handler(CategoryArchived)
async def invalidate_category_archived_cache(
    event: CategoryArchived, context: EventHandlerContext
) -> None:
    del event
    await _invalidate(context)
