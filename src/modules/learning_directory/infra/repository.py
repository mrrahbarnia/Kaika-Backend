from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from ..application.interfaces import CatalogItemDetails
from .db_models import (
    CatalogItemModel,
    CurriculumCatalogItemModel,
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
    academic: int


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
        """
        INSERT INTO learning_directory_state (
            singleton_id, catalog_version, instructor_version,
            resource_version, academic_version, updated_at
        ) VALUES (
            1, 0, 0, 0, 0, :at
        )
        ON CONFLICT (singleton_id) DO NOTHING
        RETURNING singleton_id;
        """
        statement = (
            postgresql_insert(LearningDirectoryStateModel)
            .values(
                {
                    LearningDirectoryStateModel.singleton_id: 1,
                    LearningDirectoryStateModel.catalog_version: 0,
                    LearningDirectoryStateModel.instructor_version: 0,
                    LearningDirectoryStateModel.resource_version: 0,
                    LearningDirectoryStateModel.academic_version: 0,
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
        """
        -- If db_lock is active:
        SELECT set_config('lock_timeout', :lock_timeout, true);

        SELECT
            catalog_version, instructor_version,
            resource_version, academic_version
        FROM learning_directory_state
        WHERE singleton_id = 1
        FOR UPDATE;
        """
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
                LearningDirectoryStateModel.academic_version,
            )
            .where(LearningDirectoryStateModel.singleton_id == 1)
            .with_for_update()
        )
        catalog_version, instructor_version, resource_version, academic_version = (
            (await session.execute(statement)).tuples().one()
        )
        return DirectoryVersions(
            catalog=int(catalog_version),
            instructors=int(instructor_version),
            resources=int(resource_version),
            academic=int(academic_version),
        )

    async def lock_versions_for_read(self, session: AsyncSession) -> DirectoryVersions:
        """
        SELECT
            catalog_version, instructor_version,
            resource_version, academic_version
        FROM learning_directory_state
        WHERE singleton_id = 1
        FOR SHARE;
        """
        statement = (
            sa.select(
                LearningDirectoryStateModel.catalog_version,
                LearningDirectoryStateModel.instructor_version,
                LearningDirectoryStateModel.resource_version,
                LearningDirectoryStateModel.academic_version,
            )
            .where(LearningDirectoryStateModel.singleton_id == 1)
            # Select for share
            # Multiple API can read the value
            # Reconciliation must wait untill all reads finish their transactions
            # Read transaction must wait untill reconciliation finish its transaction
            .with_for_update(read=True)
        )
        catalog_version, instructor_version, resource_version, academic_version = (
            (await session.execute(statement)).tuples().one()
        )
        return DirectoryVersions(
            catalog=int(catalog_version),
            instructors=int(instructor_version),
            resources=int(resource_version),
            academic=int(academic_version),
        )

    async def update_versions(
        self, session: AsyncSession, versions: DirectoryVersions, *, at: datetime
    ) -> None:
        """
        UPDATE learning_directory_state
        SET catalog_version = :catalog_version,
            instructor_version = :instructor_version,
            resource_version = :resource_version,
            academic_version = :academic_version,
            updated_at = :at
        WHERE singleton_id = 1;
        """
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
                    LearningDirectoryStateModel.academic_version: versions.academic,
                    LearningDirectoryStateModel.updated_at: at,
                }
            )
        )

    async def all_catalog_items(
        self, session: AsyncSession
    ) -> tuple[CatalogItemRecord, ...]:
        """
        SELECT
            id, parent_id, name, item_type, is_active,
            created_at, updated_at, deleted_at
        FROM learning_directory_catalog_items;
        """
        models = (await session.scalars(sa.select(CatalogItemModel))).all()
        return tuple(self._catalog_record(model) for model in models)

    async def active_catalog_items(
        self, session: AsyncSession
    ) -> tuple[CatalogItemRecord, ...]:
        """
        SELECT
            id, parent_id, name, item_type, is_active,
            created_at, updated_at, deleted_at
        FROM learning_directory_catalog_items
        WHERE is_active IS TRUE
        ORDER BY parent_id ASC NULLS FIRST, id ASC;
        """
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
        """
        INSERT INTO learning_directory_catalog_items (
            id, parent_id, name, item_type, is_active,
            created_at, updated_at, deleted_at
        ) VALUES (
            :id, :parent_id, :name, :item_type, true,
            :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET name = EXCLUDED.name,
            item_type = EXCLUDED.item_type,
            is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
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
        """
        UPDATE learning_directory_catalog_items
        SET is_active = false,
            updated_at = :at,
            deleted_at = :at
        WHERE id IN (:item_ids...);
        """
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
        """
        SELECT id, name, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_instructors;

        SELECT instructor_id, catalog_id
        FROM learning_directory_instructor_catalog_items
        WHERE instructor_id IN (:instructor_ids...)
        ORDER BY instructor_id ASC, catalog_id ASC;
        """
        models = (await session.scalars(sa.select(InstructorModel))).all()
        return await self._instructor_records(session, tuple(models))

    async def active_instructors(
        self, session: AsyncSession
    ) -> tuple[InstructorRecord, ...]:
        """
        SELECT id, name, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_instructors
        WHERE is_active IS TRUE
        ORDER BY id ASC;

        SELECT instructor_id, catalog_id
        FROM learning_directory_instructor_catalog_items
        WHERE instructor_id IN (:instructor_ids...)
        ORDER BY instructor_id ASC, catalog_id ASC;
        """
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
        """
        INSERT INTO learning_directory_instructors (
            id, name, is_active, created_at, updated_at, deleted_at
        ) VALUES (
            :id, :name, true, :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET name = EXCLUDED.name,
            is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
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
        """
        DELETE FROM learning_directory_instructor_catalog_items
        WHERE instructor_id IN (:instructor_ids...);

        INSERT INTO learning_directory_instructor_catalog_items (
            instructor_id, catalog_id
        ) VALUES (
            :instructor_id, :catalog_id
        ), ...;
        """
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
        """
        UPDATE learning_directory_instructors
        SET is_active = false,
            updated_at = :at,
            deleted_at = :at
        WHERE id IN (:instructor_ids...);
        """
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
        """
        SELECT id, name, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_resources;
        """
        models = (await session.scalars(sa.select(ResourceModel))).all()
        return tuple(self._resource_record(model) for model in models)

    async def active_resources(
        self, session: AsyncSession
    ) -> tuple[ResourceRecord, ...]:
        """
        SELECT id, name, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_resources
        WHERE is_active IS TRUE
        ORDER BY id ASC;
        """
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
        """
        INSERT INTO learning_directory_resources (
            id, name, is_active, created_at, updated_at, deleted_at
        ) VALUES (
            :id, :name, true, :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET name = EXCLUDED.name,
            is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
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
        """
        UPDATE learning_directory_resources
        SET is_active = false,
            updated_at = :at,
            deleted_at = :at
        WHERE id IN (:resource_ids...);
        """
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

    async def all_curriculum_catalog_items(
        self, session: AsyncSession
    ) -> dict[domain.CurriculumId, tuple[domain.CatalogItemId, ...]]:
        """
        SELECT curriculum_id, catalog_id
        FROM learning_directory_curriculum_catalog_items;
        """
        rows = (
            (
                await session.execute(
                    sa.select(
                        CurriculumCatalogItemModel.curriculum_id,
                        CurriculumCatalogItemModel.catalog_id,
                    )
                )
            )
            .tuples()
            .all()
        )
        catalog_by_curriculum: dict[
            domain.CurriculumId, list[domain.CatalogItemId]
        ] = {}
        for curriculum_id, catalog_id in rows:
            catalog_by_curriculum.setdefault(curriculum_id, []).append(catalog_id)
        return {
            c_id: tuple(sorted(cat_ids, key=str))
            for c_id, cat_ids in catalog_by_curriculum.items()
        }

    async def replace_curriculum_catalog_items(
        self,
        session: AsyncSession,
        items: tuple[domain.CurriculumManifestItem, ...],
    ) -> None:
        """
        DELETE FROM learning_directory_curriculum_catalog_items
        WHERE curriculum_id IN (:curriculum_ids...);

        INSERT INTO learning_directory_curriculum_catalog_items (
            curriculum_id, catalog_id
        ) VALUES (
            :curriculum_id, :catalog_id
        ), ...;
        """
        if not items:
            return
        curriculum_ids = tuple(item.curriculum_id for item in items)
        await session.execute(
            sa.delete(CurriculumCatalogItemModel).where(
                CurriculumCatalogItemModel.curriculum_id.in_(curriculum_ids)
            )
        )
        values: list[dict[object, object]] = [
            {
                CurriculumCatalogItemModel.curriculum_id: item.curriculum_id,
                CurriculumCatalogItemModel.catalog_id: catalog_id,
            }
            for item in items
            for catalog_id in item.catalog_ids
        ]
        if values:
            await session.execute(sa.insert(CurriculumCatalogItemModel).values(values))

    async def _instructor_records(
        self, session: AsyncSession, models: tuple[InstructorModel, ...]
    ) -> tuple[InstructorRecord, ...]:
        """
        SELECT instructor_id, catalog_id
        FROM learning_directory_instructor_catalog_items
        WHERE instructor_id IN (:instructor_ids...)
        ORDER BY instructor_id ASC, catalog_id ASC;
        """
        if not models:
            return ()

        instructor_ids = tuple(model.id for model in models)
        relationships = (
            (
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
            )
            .tuples()
            .all()
        )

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

    async def get_active_catalog_items_for_curricula(
        self, session: AsyncSession, curriculum_ids: frozenset[UUID]
    ) -> tuple[CatalogItemRecord, ...]:
        """
        WITH RECURSIVE descendants(id) AS (
            SELECT ci.id
            FROM learning_directory_catalog_items ci
            JOIN learning_directory_curriculum_catalog_items cci ON cci.catalog_id = ci.id
            WHERE cci.curriculum_id IN (:curriculum_ids...)
              AND ci.is_active IS TRUE
            UNION
            SELECT child.id
            FROM learning_directory_catalog_items child, descendants
            WHERE child.parent_id = descendants.id
              AND child.is_active IS TRUE
        ),
        ancestors(id) AS (
            SELECT ci.parent_id AS id
            FROM learning_directory_catalog_items ci
            JOIN learning_directory_curriculum_catalog_items cci ON cci.catalog_id = ci.id
            WHERE cci.curriculum_id IN (:curriculum_ids...)
              AND ci.is_active IS TRUE
              AND ci.parent_id IS NOT NULL
            UNION
            SELECT parent.parent_id AS id
            FROM learning_directory_catalog_items parent, ancestors
            WHERE parent.id = ancestors.id
              AND parent.is_active IS TRUE
              AND parent.parent_id IS NOT NULL
        )
        SELECT ci.id, ci.parent_id, ci.name, ci.item_type, ci.is_active, ci.created_at, ci.updated_at, ci.deleted_at
        FROM learning_directory_catalog_items ci
        JOIN (
            SELECT id FROM descendants
            UNION
            SELECT id FROM ancestors
        ) combined_ids ON ci.id = combined_ids.id
        WHERE ci.is_active IS TRUE
        ORDER BY ci.parent_id ASC NULLS FIRST, ci.id ASC;
        """
        if not curriculum_ids:
            return ()

        descendants = (
            sa.select(CatalogItemModel.id)
            .join(
                CurriculumCatalogItemModel,
                CurriculumCatalogItemModel.catalog_id == CatalogItemModel.id,
            )
            .where(
                CurriculumCatalogItemModel.curriculum_id.in_(curriculum_ids),
                CatalogItemModel.is_active.is_(True),
            )
        ).cte("descendants", recursive=True)

        child = so.aliased(CatalogItemModel, name="child")
        descendants = descendants.union(
            sa.select(child.id).where(
                child.parent_id == descendants.c.id,
                child.is_active.is_(True),
            )
        )

        ancestors = (
            sa.select(CatalogItemModel.parent_id.label("id"))
            .join(
                CurriculumCatalogItemModel,
                CurriculumCatalogItemModel.catalog_id == CatalogItemModel.id,
            )
            .where(
                CurriculumCatalogItemModel.curriculum_id.in_(curriculum_ids),
                CatalogItemModel.is_active.is_(True),
                CatalogItemModel.parent_id.is_not(None),
            )
        ).cte("ancestors", recursive=True)

        parent = so.aliased(CatalogItemModel, name="parent")
        ancestors = ancestors.union(
            sa.select(parent.parent_id.label("id")).where(
                parent.id == ancestors.c.id,
                parent.is_active.is_(True),
                parent.parent_id.is_not(None),
            )
        )

        combined_ids = sa.union(
            sa.select(descendants.c.id), sa.select(ancestors.c.id)
        ).subquery("combined_ids")

        statement = (
            sa.select(CatalogItemModel)
            .join(combined_ids, CatalogItemModel.id == combined_ids.c.id)
            .where(CatalogItemModel.is_active.is_(True))
            .order_by(
                CatalogItemModel.parent_id.asc().nulls_first(),
                CatalogItemModel.id.asc(),
            )
        )
        models = (await session.scalars(statement)).all()
        return tuple(self._catalog_record(model) for model in models)

    async def valid_section_leaf_ids(
        self,
        session: AsyncSession,
        curriculum_ids: frozenset[UUID],
        section_ids: frozenset[UUID],
    ) -> frozenset[domain.CatalogItemId]:
        """
        SELECT DISTINCT s.id
        FROM learning_directory_catalog_items s
        JOIN learning_directory_catalog_items ch ON ch.id = s.parent_id
        JOIN learning_directory_catalog_items co ON co.id = ch.parent_id
        JOIN learning_directory_curriculum_catalog_items c_cat ON (
            c_cat.curriculum_id IN (:curriculum_ids...)
            AND (
                c_cat.catalog_id = s.id
                OR c_cat.catalog_id = ch.id
                OR c_cat.catalog_id = co.id
                OR (co.parent_id IS NOT NULL AND c_cat.catalog_id = co.parent_id)
            )
        )
        WHERE s.id IN (:section_ids...)
          AND s.item_type = 'SECTION'
          AND s.is_active IS TRUE
          AND ch.item_type = 'CHAPTER'
          AND ch.is_active IS TRUE
          AND co.item_type = 'COURSE'
          AND co.is_active IS TRUE;
        """
        if not curriculum_ids or not section_ids:
            return frozenset()

        section = so.aliased(CatalogItemModel, name="section")
        chapter = so.aliased(CatalogItemModel, name="chapter")
        course = so.aliased(CatalogItemModel, name="course")
        curriculum_catalog = so.aliased(
            CurriculumCatalogItemModel, name="curriculum_catalog"
        )

        statement = (
            sa.select(section.id)
            .join(chapter, chapter.id == section.parent_id)
            .join(course, course.id == chapter.parent_id)
            .join(
                curriculum_catalog,
                sa.and_(
                    curriculum_catalog.curriculum_id.in_(curriculum_ids),
                    sa.or_(
                        curriculum_catalog.catalog_id == section.id,
                        curriculum_catalog.catalog_id == chapter.id,
                        curriculum_catalog.catalog_id == course.id,
                        sa.and_(
                            course.parent_id.is_not(None),
                            curriculum_catalog.catalog_id == course.parent_id,
                        ),
                    ),
                ),
            )
            .where(
                section.id.in_(section_ids),
                section.item_type == domain.CatalogItemType.SECTION,
                section.is_active.is_(True),
                chapter.item_type == domain.CatalogItemType.CHAPTER,
                chapter.is_active.is_(True),
                course.item_type == domain.CatalogItemType.COURSE,
                course.is_active.is_(True),
            )
            .distinct()
        )
        rows = (await session.scalars(statement)).all()

        return frozenset(domain.CatalogItemId(rid) for rid in rows)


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
    async def active_ids(
        self,
        session: AsyncSession,
        item_ids: frozenset[UUID],
        *,
        allowed_types: frozenset[str] | None = None,
    ) -> frozenset[UUID]:
        """
        SELECT id
        FROM learning_directory_catalog_items
        WHERE id IN (:item_ids...)
          AND is_active IS TRUE
          [AND item_type IN (:allowed_types...)]
        FOR KEY SHARE;
        """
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

    async def get_catalog_details_batch(
        self,
        session: AsyncSession,
        catalog_ids: frozenset[UUID],
    ) -> dict[UUID, CatalogItemDetails]:
        """
        WITH RECURSIVE ancestor_tree(id, parent_id) AS (
            SELECT id, parent_id
            FROM learning_directory_catalog_items
            WHERE id IN (:catalog_ids...) AND is_active IS TRUE
            UNION ALL
            SELECT parent.id, parent.parent_id
            FROM learning_directory_catalog_items AS parent
            JOIN ancestor_tree ON parent.id = ancestor_tree.parent_id
            WHERE parent.is_active IS TRUE
        )
        SELECT
            id, parent_id, name, item_type, is_active,
            created_at, updated_at, deleted_at
        FROM learning_directory_catalog_items
        WHERE id IN (
            SELECT id FROM ancestor_tree
        )
        FOR KEY SHARE;
        """
        if not catalog_ids:
            return {}

        cte = (
            sa.select(
                CatalogItemModel.id,
                CatalogItemModel.parent_id,
            )
            .where(
                CatalogItemModel.id.in_(catalog_ids),
                CatalogItemModel.is_active.is_(True),
            )
            .cte(name="ancestor_tree", recursive=True)
        )

        parent_alias = so.aliased(CatalogItemModel, name="parent")
        recursive_query = (
            sa.select(
                parent_alias.id,
                parent_alias.parent_id,
            )
            .select_from(parent_alias)
            .join(
                cte,
                parent_alias.id == cte.c.parent_id,
            )
            .where(
                parent_alias.is_active.is_(True),
            )
        )

        ancestor_cte = cte.union_all(recursive_query)

        statement = (
            sa.select(CatalogItemModel)
            .where(CatalogItemModel.id.in_(sa.select(ancestor_cte.c.id)))
            .with_for_update(read=True, key_share=True)
        )
        items = tuple((await session.scalars(statement)).all())
        if not items:
            return {}

        items_map: dict[UUID, CatalogItemModel] = {model.id: model for model in items}
        result: dict[UUID, CatalogItemDetails] = {}
        for req_id in catalog_ids:
            item = items_map.get(req_id)
            if item is None:
                continue

            course_id: UUID | None = None
            course_name: str | None = None
            subject_id: UUID | None = None
            subject_name: str | None = None

            if item.item_type is domain.CatalogItemType.SUBJECT:
                subject_id = item.id
                subject_name = item.name
            elif item.item_type is domain.CatalogItemType.COURSE:
                course_id = item.id
                course_name = item.name
                if item.parent_id and item.parent_id in items_map:
                    parent_subj = items_map[item.parent_id]
                    if parent_subj.item_type is domain.CatalogItemType.SUBJECT:
                        subject_id = parent_subj.id
                        subject_name = parent_subj.name
            else:
                curr: CatalogItemModel | None = item
                while curr is not None and curr.parent_id is not None:
                    curr = items_map.get(curr.parent_id)
                    if curr is not None:
                        if (
                            curr.item_type is domain.CatalogItemType.COURSE
                            and course_id is None
                        ):
                            course_id = curr.id
                            course_name = curr.name
                        elif curr.item_type is domain.CatalogItemType.SUBJECT:
                            subject_id = curr.id
                            subject_name = curr.name
                            break

            result[req_id] = CatalogItemDetails(
                catalog_id=req_id,
                name=item.name,
                subject_id=subject_id if subject_id is not None else item.id,
                subject_name=subject_name,
                item_type=item.item_type.value,
                course_id=course_id,
                course_name=course_name,
            )

        return result


class PostgresDirectoryReferenceLookup:
    async def active_resource_ids(
        self, session: AsyncSession, resource_ids: frozenset[UUID]
    ) -> frozenset[UUID]:
        """
        SELECT id
        FROM learning_directory_resources
        WHERE id IN (:resource_ids...)
          AND is_active IS TRUE
        FOR KEY SHARE;
        """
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
        """
        SELECT id
        FROM learning_directory_instructors
        WHERE id IN (:instructor_ids...)
          AND is_active IS TRUE
        FOR KEY SHARE;
        """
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
