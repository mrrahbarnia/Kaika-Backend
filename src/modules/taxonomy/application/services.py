from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.shared.const import DBLock, DomainEvent

from .. import domain
from ..infra import PostgresCategoryRepository, RedisCategoryCache
from . import errors
from .models import (
    ActorContext,
    CreateCategoryCommand,
    RenameCategoryCommand,
)


def _integrity_constraint_name(error: IntegrityError) -> str | None:
    original_error = error.orig
    driver_error = original_error.__cause__ if original_error is not None else None
    for candidate in (original_error, driver_error):
        constraint_name = getattr(candidate, "constraint_name", None)
        if isinstance(constraint_name, str):
            return constraint_name
    return None


def _now() -> datetime:
    return datetime.now(UTC)


class CategoryService:
    def __init__(
        self,
        *,
        repo: PostgresCategoryRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        cache: RedisCategoryCache,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._cache = cache

    async def create(
        self, actor: ActorContext, command: CreateCategoryCommand
    ) -> domain.CategoryId:
        self._require_admin(actor)

        category = domain.Category(
            category_id=domain.CategoryId(uuid7()),
            name=command.name,
            parent_id=command.parent_id,
            created_by=actor.user_id,
            created_at=_now(),
        )
        try:
            async with self._session_maker.begin() as session:
                if command.parent_id is not None:
                    ancestry = await self._repo.lock_ancestry(
                        session, command.parent_id
                    )
                    if (not ancestry) or (
                        ancestry[-1].category_id != command.parent_id
                    ):
                        raise errors.CategoryNotFound(str(command.parent_id))

                    for ancestor in ancestry:
                        ancestor.assert_can_accept_child()

                await self._repo.add(session, category)
                await self._outbox_writer.write(
                    session=session,
                    events=category.collect_events(),
                    schema_version=1,
                )

        except IntegrityError as error:
            if (
                _integrity_constraint_name(error)
                == "uq_taxonomy_category_sibling_name"
            ):
                raise errors.DuplicateCategoryName(
                    "category name already exists under this parent"
                ) from error
            raise

        await self._cache.invalidate()
        return category.category_id

    async def rename(self, actor: ActorContext, command: RenameCategoryCommand) -> None:
        self._require_admin(actor)

        try:
            async with self._session_maker.begin() as session:
                category = await self._repo.get(
                    session, command.category_id, db_lock=DBLock(is_active=True)
                )
                if category is None:
                    raise errors.CategoryNotFound(str(command.category_id))

                category.rename(name=command.name, renamed_by=actor.user_id, at=_now())
                await self._repo.update(session, category)
                await self._outbox_writer.write(
                    session=session,
                    events=category.collect_events(),
                    schema_version=1,
                )

        except IntegrityError as error:
            if (
                _integrity_constraint_name(error)
                == "uq_taxonomy_category_sibling_name"
            ):
                raise errors.DuplicateCategoryName(
                    "category name already exists under this parent"
                ) from error
            raise

        await self._cache.invalidate()

    async def archive_subtree(
        self, actor: ActorContext, category_id: domain.CategoryId
    ) -> int:
        self._require_admin(actor)

        archived_at = _now()

        async with self._session_maker.begin() as session:
            ancestry = await self._repo.lock_ancestry(session, category_id)
            if not ancestry or ancestry[-1].category_id != category_id:
                raise errors.CategoryNotFound(str(category_id))

            categories = await self._repo.lock_subtree(session, category_id)

            archived_count = 0
            collected_events: list[DomainEvent] = []
            for category in categories:
                was_active = category.is_active
                category.archive(archived_by=actor.user_id, at=archived_at)
                if was_active:
                    archived_count += 1
                    await self._repo.update(session, category)
                    collected_events.extend(category.collect_events())

            await self._outbox_writer.write(
                session=session, events=collected_events, schema_version=1
            )

        await self._cache.invalidate()

        return archived_count

    @staticmethod
    def _require_admin(actor: ActorContext) -> None:
        if not actor.is_platform_admin:
            raise errors.TaxonomyAccessDenied("platform administrator required")
