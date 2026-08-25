from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..infra.repository import LearningCatalogRepository
from .models import CatalogItemView, CatalogReadResult


class LearningCatalogQueryService:
    def __init__(
        self,
        *,
        repo: LearningCatalogRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def read(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> CatalogReadResult:
        async with self._session_maker.begin() as session:
            version = await self._repo.lock_version_for_read(session)
            if (match_any_version) or (version in known_versions):
                return CatalogReadResult(version=version, items=None)
            records = await self._repo.active_items(session)
        return CatalogReadResult(
            version=version,
            items=tuple(
                CatalogItemView(
                    item_id=item.item_id,
                    parent_id=item.parent_id,
                    name=item.name,
                )
                for item in records
            ),
        )
