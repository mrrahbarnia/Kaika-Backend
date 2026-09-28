from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    CatalogItemModel,
    InstructorCatalogItemModel,
    InstructorModel,
    LearningDirectoryStateModel,
    ResourceModel,
)


@dataclass(frozen=True)
class DirectoryVersions:
    catalog: int
    instructors: int
    resources: int


@dataclass(frozen=True)
class CatalogItemRecord:
    item_id: domain.CatalogItemId
    parent_id: domain.CatalogItemId | None
    name: str
    item_type: domain.CatalogItemType
    is_active: bool


@dataclass(frozen=True)
class InstructorRecord:
    instructor_id: domain.InstructorId
    name: str
    catalog_ids: tuple[domain.CatalogItemId, ...]
    is_active: bool


@dataclass(frozen=True)
class ResourceRecord:
    resource_id: domain.ResourceId
    name: str
    is_active: bool


class LearningDirectoryRepository:
    async def add_state_if_missing(
        self, session: AsyncSession, *, at: datetime
    ) -> bool:
        statement = (
            postgresql_insert(LearningDirectoryStateModel)
            .values(
                {
                    LearningDirectoryStateModel.singleton_id: 1,
                    LearningDirectoryStateModel.catalog_version: 0,
                    LearningDirectoryStateModel.instructor_version: 0,
                    LearningDirectoryStateModel.resource_version: 0,
                    LearningDirectoryStateModel.updated_at: at,
                }
            )
            .on_conflict_do_nothing(
                index_elements=[LearningDirectoryStateModel.singleton_id]
            )
            .returning(LearningDirectoryStateModel.singleton_id)
        )
        return (await session.scalar(statement)) is not None

    async def lock_versions(
        self, session: AsyncSession, *, db_lock: DBLock
    ) -> DirectoryVersions:
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
        statement = (
            sa.select(
                LearningDirectoryStateModel.catalog_version,
                LearningDirectoryStateModel.instructor_version,
                LearningDirectoryStateModel.resource_version,
            )
            .where(LearningDirectoryStateModel.singleton_id == 1)
            .with_for_update()
        )
        catalog_version, instructor_version, resource_version = (
            (await session.execute(statement)).tuples().one()
        )
        return DirectoryVersions(
            catalog=int(catalog_version),
            instructors=int(instructor_version),
            resources=int(resource_version),
        )

    async def lock_versions_for_read(self, session: AsyncSession) -> DirectoryVersions:
        statement = (
            sa.select(
                LearningDirectoryStateModel.catalog_version,
                LearningDirectoryStateModel.instructor_version,
                LearningDirectoryStateModel.resource_version,
            )
            .where(LearningDirectoryStateModel.singleton_id == 1)
            # Select for share
            # Multiple API can read the value
            # Reconciliation must wait untill all reads finish their transactions
            # Read transaction must wait untill reconciliation finish its transaction
            .with_for_update(read=True)
        )
        catalog_version, instructor_version, resource_version = (
            (await session.execute(statement)).tuples().one()
        )
        return DirectoryVersions(
            catalog=int(catalog_version),
            instructors=int(instructor_version),
            resources=int(resource_version),
        )

    async def update_versions(
        self, session: AsyncSession, versions: DirectoryVersions, *, at: datetime
    ) -> None:
        await session.execute(
            sa.update(LearningDirectoryStateModel)
            .where(LearningDirectoryStateModel.singleton_id == 1)
            .values(
                {
                    LearningDirectoryStateModel.catalog_version: versions.catalog,
                    LearningDirectoryStateModel.instructor_version: (
                        versions.instructors
                    ),
                    LearningDirectoryStateModel.resource_version: versions.resources,
                    LearningDirectoryStateModel.updated_at: at,
                }
            )
        )

    async def all_catalog_items(
        self, session: AsyncSession
    ) -> tuple[CatalogItemRecord, ...]:
        models = (await session.scalars(sa.select(CatalogItemModel))).all()
        return tuple(self._catalog_record(model) for model in models)

    async def active_catalog_items(
        self, session: AsyncSession
    ) -> tuple[CatalogItemRecord, ...]:
        statement = (
            sa.select(CatalogItemModel)
            .where(CatalogItemModel.is_active.is_(True))
            .order_by(
                CatalogItemModel.parent_id.asc().nulls_first(),
                CatalogItemModel.id.asc(),
            )
        )
        models = (await session.scalars(statement)).all()
        return tuple(self._catalog_record(model) for model in models)

    async def upsert_catalog_items(
        self,
        session: AsyncSession,
        items: tuple[domain.CatalogManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        statement = postgresql_insert(CatalogItemModel).values(
            [
                {
                    CatalogItemModel.id: item.item_id,
                    CatalogItemModel.parent_id: item.parent_id,
                    CatalogItemModel.name: item.name,
                    CatalogItemModel.item_type: item.item_type,
                    CatalogItemModel.is_active: True,
                    CatalogItemModel.created_at: at,
                    CatalogItemModel.updated_at: at,
                    CatalogItemModel.deleted_at: None,
                }
                for item in items
            ]
        )
        statement = statement.on_conflict_do_update(
            index_elements=[CatalogItemModel.id],
            set_={
                CatalogItemModel.name: statement.excluded.name,
                CatalogItemModel.item_type: statement.excluded.item_type,
                CatalogItemModel.is_active: True,
                CatalogItemModel.updated_at: at,
                CatalogItemModel.deleted_at: None,
            },
        )
        await session.execute(statement)

    async def soft_delete_catalog_items(
        self,
        session: AsyncSession,
        item_ids: tuple[domain.CatalogItemId, ...],
        *,
        at: datetime,
    ) -> None:
        await session.execute(
            sa.update(CatalogItemModel)
            .where(CatalogItemModel.id.in_(item_ids))
            .values(
                {
                    CatalogItemModel.is_active: False,
                    CatalogItemModel.updated_at: at,
                    CatalogItemModel.deleted_at: at,
                }
            )
        )

    async def all_instructors(
        self, session: AsyncSession
    ) -> tuple[InstructorRecord, ...]:
        models = (await session.scalars(sa.select(InstructorModel))).all()
        return await self._instructor_records(session, tuple(models))

    async def active_instructors(
        self, session: AsyncSession
    ) -> tuple[InstructorRecord, ...]:
        models = (
            await session.scalars(
                sa.select(InstructorModel)
                .where(InstructorModel.is_active.is_(True))
                .order_by(InstructorModel.id.asc())
            )
        ).all()
        return await self._instructor_records(session, tuple(models))

    async def upsert_instructors(
        self,
        session: AsyncSession,
        items: tuple[domain.InstructorManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        statement = postgresql_insert(InstructorModel).values(
            [
                {
                    InstructorModel.id: item.instructor_id,
                    InstructorModel.name: item.name,
                    InstructorModel.is_active: True,
                    InstructorModel.created_at: at,
                    InstructorModel.updated_at: at,
                    InstructorModel.deleted_at: None,
                }
                for item in items
            ]
        )
        statement = statement.on_conflict_do_update(
            index_elements=[InstructorModel.id],
            set_={
                InstructorModel.name: statement.excluded.name,
                InstructorModel.is_active: True,
                InstructorModel.updated_at: at,
                InstructorModel.deleted_at: None,
            },
        )
        await session.execute(statement)

    async def replace_instructor_catalog_items(
        self,
        session: AsyncSession,
        items: tuple[domain.InstructorManifestItem, ...],
    ) -> None:
        instructor_ids = tuple(item.instructor_id for item in items)
        await session.execute(
            sa.delete(InstructorCatalogItemModel).where(
                InstructorCatalogItemModel.instructor_id.in_(instructor_ids)
            )
        )
        await session.execute(
            sa.insert(InstructorCatalogItemModel).values(
                [
                    {
                        InstructorCatalogItemModel.instructor_id: item.instructor_id,
                        InstructorCatalogItemModel.catalog_id: catalog_id,
                    }
                    for item in items
                    for catalog_id in item.catalog_ids
                ]
            )
        )

    async def soft_delete_instructors(
        self,
        session: AsyncSession,
        instructor_ids: tuple[domain.InstructorId, ...],
        *,
        at: datetime,
    ) -> None:
        await session.execute(
            sa.update(InstructorModel)
            .where(InstructorModel.id.in_(instructor_ids))
            .values(
                {
                    InstructorModel.is_active: False,
                    InstructorModel.updated_at: at,
                    InstructorModel.deleted_at: at,
                }
            )
        )

    async def all_resources(self, session: AsyncSession) -> tuple[ResourceRecord, ...]:
        models = (await session.scalars(sa.select(ResourceModel))).all()
        return tuple(self._resource_record(model) for model in models)

    async def active_resources(
        self, session: AsyncSession
    ) -> tuple[ResourceRecord, ...]:
        models = (
            await session.scalars(
                sa.select(ResourceModel)
                .where(ResourceModel.is_active.is_(True))
                .order_by(ResourceModel.id.asc())
            )
        ).all()
        return tuple(self._resource_record(model) for model in models)

    async def upsert_resources(
        self,
        session: AsyncSession,
        items: tuple[domain.ResourceManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        statement = postgresql_insert(ResourceModel).values(
            [
                {
                    ResourceModel.id: item.resource_id,
                    ResourceModel.name: item.name,
                    ResourceModel.is_active: True,
                    ResourceModel.created_at: at,
                    ResourceModel.updated_at: at,
                    ResourceModel.deleted_at: None,
                }
                for item in items
            ]
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ResourceModel.id],
            set_={
                ResourceModel.name: statement.excluded.name,
                ResourceModel.is_active: True,
                ResourceModel.updated_at: at,
                ResourceModel.deleted_at: None,
            },
        )
        await session.execute(statement)

    async def soft_delete_resources(
        self,
        session: AsyncSession,
        resource_ids: tuple[domain.ResourceId, ...],
        *,
        at: datetime,
    ) -> None:
        await session.execute(
            sa.update(ResourceModel)
            .where(ResourceModel.id.in_(resource_ids))
            .values(
                {
                    ResourceModel.is_active: False,
                    ResourceModel.updated_at: at,
                    ResourceModel.deleted_at: at,
                }
            )
        )

    async def _instructor_records(
        self, session: AsyncSession, models: tuple[InstructorModel, ...]
    ) -> tuple[InstructorRecord, ...]:
        if not models:
            return ()

        instructor_ids = tuple(model.id for model in models)
        relationships = (
            await session.execute(
                sa.select(
                    InstructorCatalogItemModel.instructor_id,
                    InstructorCatalogItemModel.catalog_id,
                )
                .where(InstructorCatalogItemModel.instructor_id.in_(instructor_ids))
                .order_by(
                    InstructorCatalogItemModel.instructor_id.asc(),
                    InstructorCatalogItemModel.catalog_id.asc(),
                )
            )
        ).tuples().all()

        catalogs_by_instructor: dict[
            domain.InstructorId, list[domain.CatalogItemId]
        ] = {domain.InstructorId(item): [] for item in instructor_ids}

        for instructor_id, catalog_id in relationships:
            catalogs_by_instructor[domain.InstructorId(instructor_id)].append(
                domain.CatalogItemId(catalog_id)
            )

        return tuple(
            InstructorRecord(
                instructor_id=domain.InstructorId(model.id),
                name=model.name,
                catalog_ids=tuple(
                    catalogs_by_instructor[domain.InstructorId(model.id)]
                ),
                is_active=model.is_active,
            )
            for model in models
        )

    @staticmethod
    def _catalog_record(model: CatalogItemModel) -> CatalogItemRecord:
        return CatalogItemRecord(
            item_id=domain.CatalogItemId(model.id),
            parent_id=(
                domain.CatalogItemId(model.parent_id)
                if model.parent_id is not None
                else None
            ),
            name=model.name,
            item_type=model.item_type,
            is_active=model.is_active,
        )

    @staticmethod
    def _resource_record(model: ResourceModel) -> ResourceRecord:
        return ResourceRecord(
            resource_id=domain.ResourceId(model.id),
            name=model.name,
            is_active=model.is_active,
        )


def _to_catalog_item_type(
    val: str | domain.CatalogItemType,
) -> domain.CatalogItemType:
    if isinstance(val, domain.CatalogItemType):
        return val
    try:
        return domain.CatalogItemType[val.upper()]
    except KeyError:
        return domain.CatalogItemType(val.lower())


class PostgresCatalogItemLookup:
    async def is_active(
        self,
        session: AsyncSession,
        item_id: UUID,
        *,
        expected_type: str | None = None,
    ) -> bool:
        statement = (
            sa.select(CatalogItemModel.id)
            .where(
                CatalogItemModel.id == item_id,
                CatalogItemModel.is_active.is_(True),
            )
            .with_for_update(read=True, key_share=True)
        )
        if expected_type is not None:
            resolved_type = _to_catalog_item_type(expected_type)
            statement = statement.where(CatalogItemModel.item_type == resolved_type)
        return (await session.scalar(statement)) is not None

    async def active_ids(
        self,
        session: AsyncSession,
        item_ids: frozenset[UUID],
        *,
        allowed_types: frozenset[str] | None = None,
    ) -> frozenset[UUID]:
        if not item_ids:
            return frozenset()
        statement = (
            sa.select(CatalogItemModel.id)
            .where(
                CatalogItemModel.id.in_(item_ids),
                CatalogItemModel.is_active.is_(True),
            )
            .with_for_update(read=True, key_share=True)
        )
        if allowed_types is not None:
            resolved_types = {_to_catalog_item_type(t) for t in allowed_types}
            statement = statement.where(CatalogItemModel.item_type.in_(resolved_types))
        return frozenset((await session.scalars(statement)).all())


class PostgresDirectoryReferenceLookup:
    async def active_resource_ids(
        self, session: AsyncSession, resource_ids: frozenset[UUID]
    ) -> frozenset[UUID]:
        if not resource_ids:
            return frozenset()
        statement = (
            sa.select(ResourceModel.id)
            .where(
                ResourceModel.id.in_(resource_ids),
                ResourceModel.is_active.is_(True),
            )
            .with_for_update(read=True, key_share=True)
        )
        return frozenset((await session.scalars(statement)).all())

    async def active_instructor_ids(
        self, session: AsyncSession, instructor_ids: frozenset[UUID]
    ) -> frozenset[UUID]:
        if not instructor_ids:
            return frozenset()
        statement = (
            sa.select(InstructorModel.id)
            .where(
                InstructorModel.id.in_(instructor_ids),
                InstructorModel.is_active.is_(True),
            )
            .with_for_update(read=True, key_share=True)
        )
        return frozenset((await session.scalars(statement)).all())
