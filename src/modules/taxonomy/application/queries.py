import base64
import binascii
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.const import DBLock

from .. import domain
from ..infra import PostgresCategoryRepository, RedisCategoryCache
from . import errors
from .models import CategoryPage, CategoryView


@dataclass(frozen=True)
class _DetailCachePayload:
    schema_version: int
    category: CategoryView


@dataclass(frozen=True)
class _PageCachePayload:
    schema_version: int
    page: CategoryPage


@dataclass(frozen=True)
class _ActiveIdsCachePayload:
    schema_version: int
    category_ids: tuple[domain.CategoryId, ...]


_DETAIL_CACHE = TypeAdapter(_DetailCachePayload)
_PAGE_CACHE = TypeAdapter(_PageCachePayload)
_ACTIVE_IDS_CACHE = TypeAdapter(_ActiveIdsCachePayload)
_CACHE_SCHEMA_VERSION = 1


def _encode_cursor(normalized_name: str, category_id: domain.CategoryId) -> str:
    return base64.urlsafe_b64encode(
        f"{normalized_name}|{category_id}".encode()
    ).decode()


def _decode_cursor(value: str | None) -> tuple[str, domain.CategoryId] | None:
    if value is None:
        return None

    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        normalized_name, category_id = raw.rsplit("|", maxsplit=1)
        return normalized_name, domain.CategoryId(UUID(category_id))

    except (binascii.Error, UnicodeDecodeError, ValueError) as error:
        raise ValueError("invalid Taxonomy cursor") from error


class CategoryQueryService:
    def __init__(
        self,
        *,
        repo: PostgresCategoryRepository,
        session_maker: async_sessionmaker[AsyncSession],
        cache: RedisCategoryCache,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._cache = cache

    async def list_children(
        self,
        *,
        parent_id: domain.CategoryId | None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CategoryPage:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        generation = await self._cache.generation()
        cache_key = self._page_key(parent_id, cursor, limit)
        if generation is not None:
            cached = await self._cache.get(generation, cache_key)
            if cached is not None:
                try:
                    payload = _PAGE_CACHE.validate_json(cached)
                    self._validate_schema(payload.schema_version)
                    return payload.page

                except (ValidationError, ValueError):
                    await self._cache.discard(generation, cache_key)

        async with self._session_maker.begin() as session:
            if parent_id is not None:
                parent = await self._repo.get(
                    session,
                    parent_id,
                    active_only=True,
                    db_lock=DBLock(is_active=False),
                )
                if parent is None:
                    raise errors.CategoryNotFound(str(parent_id))

            rows = await self._repo.list_children(
                session,
                parent_id=parent_id,
                cursor=_decode_cursor(cursor),
                limit=limit,
            )
            page_rows = rows[:limit]
            views = await self._views(session, page_rows)

        next_cursor = (
            _encode_cursor(page_rows[-1].normalized_name, page_rows[-1].category_id)
            if len(rows) > limit
            else None
        )

        page = CategoryPage(items=views, next_cursor=next_cursor)
        if generation is not None:
            await self._cache.put_if_current(
                generation,
                cache_key,
                _PAGE_CACHE.dump_json(
                    _PageCachePayload(
                        schema_version=_CACHE_SCHEMA_VERSION,
                        page=page,
                    )
                ),
            )
        return page

    async def get(self, category_id: domain.CategoryId) -> CategoryView:
        generation = await self._cache.generation()
        cache_key = f"detail:{category_id}"
        if generation is not None:
            cached = await self._cache.get(generation, cache_key)
            if cached is not None:
                try:
                    payload = _DETAIL_CACHE.validate_json(cached)
                    self._validate_schema(payload.schema_version)
                    return payload.category

                except (ValidationError, ValueError):
                    await self._cache.discard(generation, cache_key)

        async with self._session_maker.begin() as session:
            category = await self._repo.get(
                session, category_id, active_only=True, db_lock=DBLock(is_active=False)
            )
            if category is None:
                raise errors.CategoryNotFound(str(category_id))

            view = (await self._views(session, [category]))[0]

        if generation is not None:
            await self._cache.put_if_current(
                generation,
                cache_key,
                _DETAIL_CACHE.dump_json(
                    _DetailCachePayload(
                        schema_version=_CACHE_SCHEMA_VERSION,
                        category=view,
                    )
                ),
            )

        return view

    async def active_category_ids(
        self, category_ids: frozenset[domain.CategoryId]
    ) -> frozenset[domain.CategoryId]:
        if not category_ids:
            return frozenset()

        generation = await self._cache.generation()
        cache_key = self._active_ids_key(category_ids)
        if generation is not None:
            cached = await self._cache.get(generation, cache_key)
            if cached is not None:
                try:
                    payload = _ACTIVE_IDS_CACHE.validate_json(cached)
                    self._validate_schema(payload.schema_version)
                    return frozenset(payload.category_ids)
                except (ValidationError, ValueError):
                    await self._cache.discard(generation, cache_key)

        typed_ids = frozenset(domain.CategoryId(item) for item in category_ids)
        async with self._session_maker.begin() as session:
            active_ids = await self._repo.active_ids(session, typed_ids)
        result = frozenset(domain.CategoryId(UUID(str(item))) for item in active_ids)
        if generation is not None:
            await self._cache.put_if_current(
                generation,
                cache_key,
                _ACTIVE_IDS_CACHE.dump_json(
                    _ActiveIdsCachePayload(
                        schema_version=_CACHE_SCHEMA_VERSION,
                        category_ids=tuple(sorted(result)),
                    )
                ),
            )
        return result

    async def _views(
        self, session: AsyncSession, categories: list[domain.Category]
    ) -> tuple[CategoryView, ...]:
        child_parents = await self._repo.parents_with_active_children(
            session, frozenset(category.category_id for category in categories)
        )
        return tuple(
            CategoryView(
                category_id=category.category_id,
                name=category.name,
                parent_id=category.parent_id,
                status=category.status,
                created_at=category.created_at,
                updated_at=category.updated_at,
                has_children=category.category_id in child_parents,
            )
            for category in categories
        )

    @staticmethod
    def _page_key(
        parent_id: domain.CategoryId | None, cursor: str | None, limit: int
    ) -> str:
        parent = str(parent_id) if parent_id is not None else "root"
        page = sha256(f"{cursor or ''}|{limit}".encode()).hexdigest()
        return f"children:{parent}:{page}"

    @staticmethod
    def _active_ids_key(category_ids: frozenset[UUID]) -> str:
        requested = ",".join(str(item) for item in sorted(category_ids))
        return f"active:{sha256(requested.encode()).hexdigest()}"

    @staticmethod
    def _validate_schema(schema_version: int) -> None:
        if schema_version != _CACHE_SCHEMA_VERSION:
            raise ValueError("unsupported Taxonomy cache schema")
