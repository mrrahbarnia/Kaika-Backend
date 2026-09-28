from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..infra.repository import LearningDirectoryRepository
from .models import (
    CatalogItemView,
    DatasetReadResult,
    InstructorView,
    ResourceView,
)


class LearningDirectoryQueryService:
    def __init__(
        self,
        *,
        repo: LearningDirectoryRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def read_catalog_items(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[CatalogItemView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).catalog
            if (match_any_version) or (version in known_versions):
                return DatasetReadResult(version=version, items=None)

            records = await self._repo.active_catalog_items(session)

        return DatasetReadResult(
            version=version,
            items=tuple(
                CatalogItemView(
                    item_id=item.item_id,
                    parent_id=item.parent_id,
                    name=item.name,
                    item_type=item.item_type,
                )
                for item in records
            ),
        )

    async def read_instructors(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[InstructorView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).instructors
            if match_any_version or version in known_versions:
                return DatasetReadResult(version=version, items=None)

            records = await self._repo.active_instructors(session)
        return DatasetReadResult(
            version=version,
            items=tuple(
                InstructorView(
                    instructor_id=item.instructor_id,
                    name=item.name,
                    catalog_ids=item.catalog_ids,
                )
                for item in records
            ),
        )

    async def read_resources(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[ResourceView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).resources
            if match_any_version or version in known_versions:
                return DatasetReadResult(version=version, items=None)

            records = await self._repo.active_resources(session)

        return DatasetReadResult(
            version=version,
            items=tuple(
                ResourceView(resource_id=item.resource_id, name=item.name)
                for item in records
            ),
        )
