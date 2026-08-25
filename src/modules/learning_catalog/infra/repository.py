from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import LearningCatalogItemModel, LearningCatalogStateModel


@dataclass(frozen=True)
class CatalogItemRecord:
    item_id: domain.CatalogItemId
    parent_id: domain.CatalogItemId | None
    name: str
    is_active: bool


class LearningCatalogRepository:
    async def lock_version(self, session: AsyncSession) -> int:
        statement = (
            sa.select(LearningCatalogStateModel.version)
            .where(LearningCatalogStateModel.singleton_id == 1)
            .with_for_update()
        )
        return int((await session.execute(statement)).scalar_one())

    async def lock_version_for_read(self, session: AsyncSession) -> int:
        statement = (
            sa.select(LearningCatalogStateModel.version)
            .where(LearningCatalogStateModel.singleton_id == 1)
            .with_for_update(read=True)
        )
        return int((await session.execute(statement)).scalar_one())

    async def update_version(
        self, session: AsyncSession, version: int, *, at: datetime
    ) -> None:
        await session.execute(
            sa.update(LearningCatalogStateModel)
            .where(LearningCatalogStateModel.singleton_id == 1)
            .values(
                {
                    LearningCatalogStateModel.version: version,
                    LearningCatalogStateModel.updated_at: at,
                }
            )
        )

    async def all_items(self, session: AsyncSession) -> tuple[CatalogItemRecord, ...]:
        models = (await session.scalars(sa.select(LearningCatalogItemModel))).all()
        return tuple(self._record(model) for model in models)

    async def active_items(
        self, session: AsyncSession
    ) -> tuple[CatalogItemRecord, ...]:
        statement = (
            sa.select(LearningCatalogItemModel)
            .where(LearningCatalogItemModel.is_active.is_(True))
            .order_by(
                LearningCatalogItemModel.parent_id.asc().nulls_first(),
                LearningCatalogItemModel.id.asc(),
            )
        )
        models = (await session.scalars(statement)).all()
        return tuple(self._record(model) for model in models)

    async def upsert_manifest_items(
        self,
        session: AsyncSession,
        items: tuple[domain.CatalogManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        statement = postgresql_insert(LearningCatalogItemModel).values(
            [
                {
                    LearningCatalogItemModel.id: item.item_id,
                    LearningCatalogItemModel.parent_id: item.parent_id,
                    LearningCatalogItemModel.name: item.name,
                    LearningCatalogItemModel.is_active: True,
                    LearningCatalogItemModel.created_at: at,
                    LearningCatalogItemModel.updated_at: at,
                    LearningCatalogItemModel.deleted_at: None,
                }
                for item in items
            ]
        )
        statement = statement.on_conflict_do_update(
            index_elements=[LearningCatalogItemModel.id],
            set_={
                LearningCatalogItemModel.name: statement.excluded.name,
                LearningCatalogItemModel.is_active: True,
                LearningCatalogItemModel.updated_at: at,
                LearningCatalogItemModel.deleted_at: None,
            },
        )
        await session.execute(statement)

    async def soft_delete(
        self,
        session: AsyncSession,
        item_ids: tuple[domain.CatalogItemId, ...],
        *,
        at: datetime,
    ) -> None:
        await session.execute(
            sa.update(LearningCatalogItemModel)
            .where(LearningCatalogItemModel.id.in_(item_ids))
            .values(
                {
                    LearningCatalogItemModel.is_active: False,
                    LearningCatalogItemModel.updated_at: at,
                    LearningCatalogItemModel.deleted_at: at,
                }
            )
        )

    @staticmethod
    def _record(model: LearningCatalogItemModel) -> CatalogItemRecord:
        return CatalogItemRecord(
            item_id=domain.CatalogItemId(model.id),
            parent_id=(
                domain.CatalogItemId(model.parent_id)
                if model.parent_id is not None
                else None
            ),
            name=model.name,
            is_active=model.is_active,
        )


class PostgresLearningCatalogLookup:
    async def is_active(self, session: AsyncSession, item_id: UUID) -> bool:
        statement = (
            sa.select(LearningCatalogItemModel.id)
            .where(
                LearningCatalogItemModel.id == item_id,
                LearningCatalogItemModel.is_active.is_(True),
            )
            .with_for_update(read=True, key_share=True)
        )
        return (await session.scalar(statement)) is not None
