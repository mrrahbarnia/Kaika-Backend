from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from ..application.interfaces import (
    AcademicContextRecord,
    AcademicTrack,
    CatalogItemDetails,
)
from .db_models import (
    AcademicTrackModel,
    CatalogItemModel,
    CurriculumCatalogItemModel,
    CurriculumModel,
    EducationStageModel,
    GradeModel,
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


@dataclass(frozen=True)
class EducationStageRecord:
    stage_id: domain.EducationStageId
    code: domain.EducationStageCode
    name: str
    position: int
    is_active: bool


@dataclass(frozen=True)
class GradeRecord:
    grade_id: domain.GradeId
    stage_id: domain.EducationStageId
    code: str
    name: str
    ordinal: int
    position: int
    is_active: bool


@dataclass(frozen=True)
class AcademicTrackRecord:
    track_id: domain.AcademicTrackId
    code: domain.AcademicTrackCode
    name: str
    position: int
    is_active: bool


@dataclass(frozen=True)
class CurriculumRecord:
    curriculum_id: domain.CurriculumId
    grade_id: domain.GradeId
    track_id: domain.AcademicTrackId | None
    catalog_ids: tuple[domain.CatalogItemId, ...]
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

    async def all_education_stages(
        self, session: AsyncSession
    ) -> tuple[EducationStageRecord, ...]:
        """
        SELECT id, code, name, position, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_education_stages;
        """
        models = (await session.scalars(sa.select(EducationStageModel))).all()
        return tuple(
            EducationStageRecord(
                stage_id=model.id,
                code=model.code,
                name=model.name,
                position=model.position,
                is_active=model.is_active,
            )
            for model in models
        )

    async def all_grades(self, session: AsyncSession) -> tuple[GradeRecord, ...]:
        """
        SELECT
            id, stage_id, code, name, ordinal, position,
            is_active, created_at, updated_at, deleted_at
        FROM learning_directory_grades;
        """
        models = (await session.scalars(sa.select(GradeModel))).all()
        return tuple(
            GradeRecord(
                grade_id=model.id,
                stage_id=model.stage_id,
                code=model.code,
                name=model.name,
                ordinal=model.ordinal,
                position=model.position,
                is_active=model.is_active,
            )
            for model in models
        )

    async def all_academic_tracks(
        self, session: AsyncSession
    ) -> tuple[AcademicTrackRecord, ...]:
        """
        SELECT id, code, name, position, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_academic_tracks;
        """
        models = (await session.scalars(sa.select(AcademicTrackModel))).all()
        return tuple(
            AcademicTrackRecord(
                track_id=model.id,
                code=model.code,
                name=model.name,
                position=model.position,
                is_active=model.is_active,
            )
            for model in models
        )

    async def all_curricula(
        self, session: AsyncSession
    ) -> tuple[CurriculumRecord, ...]:
        """
        SELECT id, grade_id, track_id, is_active, created_at, updated_at, deleted_at
        FROM learning_directory_curricula;

        SELECT curriculum_id, catalog_id
        FROM learning_directory_curriculum_catalog_items
        WHERE curriculum_id IN (:curriculum_ids...);
        """
        models = (await session.scalars(sa.select(CurriculumModel))).all()
        if not models:
            return ()
        rows = (
            (
                await session.execute(
                    sa.select(
                        CurriculumCatalogItemModel.curriculum_id,
                        CurriculumCatalogItemModel.catalog_id,
                    ).where(
                        CurriculumCatalogItemModel.curriculum_id.in_(
                            tuple(model.id for model in models)
                        )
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
        return tuple(
            CurriculumRecord(
                curriculum_id=model.id,
                grade_id=model.grade_id,
                track_id=model.track_id,
                catalog_ids=tuple(
                    sorted(catalog_by_curriculum.get(model.id, []), key=str)
                ),
                is_active=model.is_active,
            )
            for model in models
        )

    async def upsert_education_stages(
        self,
        session: AsyncSession,
        items: tuple[domain.EducationStageManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        """
        INSERT INTO learning_directory_education_stages (
            id, code, name, position, is_active,
            created_at, updated_at, deleted_at
        ) VALUES (
            :id, :code, :name, :position, true,
            :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET code = EXCLUDED.code,
            name = EXCLUDED.name,
            position = EXCLUDED.position,
            is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
        if not items:
            return
        statement = postgresql_insert(EducationStageModel).values(
            [
                {
                    EducationStageModel.id: item.stage_id,
                    EducationStageModel.code: item.code,
                    EducationStageModel.name: item.name,
                    EducationStageModel.position: item.position,
                    EducationStageModel.is_active: True,
                    EducationStageModel.created_at: at,
                    EducationStageModel.updated_at: at,
                    EducationStageModel.deleted_at: None,
                }
                for item in items
            ]
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[EducationStageModel.id],
                set_={
                    EducationStageModel.code: statement.excluded.code,
                    EducationStageModel.name: statement.excluded.name,
                    EducationStageModel.position: statement.excluded.position,
                    EducationStageModel.is_active: True,
                    EducationStageModel.updated_at: at,
                    EducationStageModel.deleted_at: None,
                },
            )
        )

    async def upsert_grades(
        self,
        session: AsyncSession,
        items: tuple[domain.GradeManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        """
        INSERT INTO learning_directory_grades (
            id, stage_id, code, name, ordinal, position,
            is_active, created_at, updated_at, deleted_at
        ) VALUES (
            :id, :stage_id, :code, :name, :ordinal, :position,
            true, :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET name = EXCLUDED.name,
            position = EXCLUDED.position,
            is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
        if not items:
            return
        statement = postgresql_insert(GradeModel).values(
            [
                {
                    GradeModel.id: item.grade_id,
                    GradeModel.stage_id: item.stage_id,
                    GradeModel.code: item.code,
                    GradeModel.name: item.name,
                    GradeModel.ordinal: item.ordinal,
                    GradeModel.position: item.position,
                    GradeModel.is_active: True,
                    GradeModel.created_at: at,
                    GradeModel.updated_at: at,
                    GradeModel.deleted_at: None,
                }
                for item in items
            ]
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[GradeModel.id],
                set_={
                    GradeModel.name: statement.excluded.name,
                    GradeModel.position: statement.excluded.position,
                    GradeModel.is_active: True,
                    GradeModel.updated_at: at,
                    GradeModel.deleted_at: None,
                },
            )
        )

    async def upsert_academic_tracks(
        self,
        session: AsyncSession,
        items: tuple[domain.AcademicTrackManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        """
        INSERT INTO learning_directory_academic_tracks (
            id, code, name, position, is_active,
            created_at, updated_at, deleted_at
        ) VALUES (
            :id, :code, :name, :position, true,
            :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET code = EXCLUDED.code,
            name = EXCLUDED.name,
            position = EXCLUDED.position,
            is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
        if not items:
            return
        statement = postgresql_insert(AcademicTrackModel).values(
            [
                {
                    AcademicTrackModel.id: item.track_id,
                    AcademicTrackModel.code: item.code,
                    AcademicTrackModel.name: item.name,
                    AcademicTrackModel.position: item.position,
                    AcademicTrackModel.is_active: True,
                    AcademicTrackModel.created_at: at,
                    AcademicTrackModel.updated_at: at,
                    AcademicTrackModel.deleted_at: None,
                }
                for item in items
            ]
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[AcademicTrackModel.id],
                set_={
                    AcademicTrackModel.code: statement.excluded.code,
                    AcademicTrackModel.name: statement.excluded.name,
                    AcademicTrackModel.position: statement.excluded.position,
                    AcademicTrackModel.is_active: True,
                    AcademicTrackModel.updated_at: at,
                    AcademicTrackModel.deleted_at: None,
                },
            )
        )

    async def upsert_curricula(
        self,
        session: AsyncSession,
        items: tuple[domain.CurriculumManifestItem, ...],
        *,
        at: datetime,
    ) -> None:
        """
        INSERT INTO learning_directory_curricula (
            id, grade_id, track_id, is_active,
            created_at, updated_at, deleted_at
        ) VALUES (
            :id, :grade_id, :track_id, true,
            :at, :at, NULL
        ), ...
        ON CONFLICT (id) DO UPDATE
        SET is_active = true,
            updated_at = :at,
            deleted_at = NULL;
        """
        if not items:
            return
        statement = postgresql_insert(CurriculumModel).values(
            [
                {
                    CurriculumModel.id: item.curriculum_id,
                    CurriculumModel.grade_id: item.grade_id,
                    CurriculumModel.track_id: item.track_id,
                    CurriculumModel.is_active: True,
                    CurriculumModel.created_at: at,
                    CurriculumModel.updated_at: at,
                    CurriculumModel.deleted_at: None,
                }
                for item in items
            ]
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[CurriculumModel.id],
                set_={
                    CurriculumModel.is_active: True,
                    CurriculumModel.updated_at: at,
                    CurriculumModel.deleted_at: None,
                },
            )
        )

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

    async def soft_delete_academic_items(
        self,
        session: AsyncSession,
        *,
        stage_ids: tuple[domain.EducationStageId, ...],
        grade_ids: tuple[domain.GradeId, ...],
        track_ids: tuple[domain.AcademicTrackId, ...],
        curriculum_ids: tuple[domain.CurriculumId, ...],
        at: datetime,
    ) -> None:
        """
        -- For non-empty stage_ids:
        UPDATE learning_directory_education_stages
        SET is_active = false, updated_at = :at, deleted_at = :at
        WHERE id IN (:stage_ids...);

        -- For non-empty grade_ids:
        UPDATE learning_directory_grades
        SET is_active = false, updated_at = :at, deleted_at = :at
        WHERE id IN (:grade_ids...);

        -- For non-empty track_ids:
        UPDATE learning_directory_academic_tracks
        SET is_active = false, updated_at = :at, deleted_at = :at
        WHERE id IN (:track_ids...);

        -- For non-empty curriculum_ids:
        UPDATE learning_directory_curricula
        SET is_active = false, updated_at = :at, deleted_at = :at
        WHERE id IN (:curriculum_ids...);
        """
        if stage_ids:
            await session.execute(
                sa.update(EducationStageModel)
                .where(EducationStageModel.id.in_(stage_ids))
                .values(
                    {
                        EducationStageModel.is_active: False,
                        EducationStageModel.updated_at: at,
                        EducationStageModel.deleted_at: at,
                    }
                )
            )
        if grade_ids:
            await session.execute(
                sa.update(GradeModel)
                .where(GradeModel.id.in_(grade_ids))
                .values(
                    {
                        GradeModel.is_active: False,
                        GradeModel.updated_at: at,
                        GradeModel.deleted_at: at,
                    }
                )
            )
        if track_ids:
            await session.execute(
                sa.update(AcademicTrackModel)
                .where(AcademicTrackModel.id.in_(track_ids))
                .values(
                    {
                        AcademicTrackModel.is_active: False,
                        AcademicTrackModel.updated_at: at,
                        AcademicTrackModel.deleted_at: at,
                    }
                )
            )
        if curriculum_ids:
            await session.execute(
                sa.update(CurriculumModel)
                .where(CurriculumModel.id.in_(curriculum_ids))
                .values(
                    {
                        CurriculumModel.is_active: False,
                        CurriculumModel.updated_at: at,
                        CurriculumModel.deleted_at: at,
                    }
                )
            )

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
        """
        SELECT id
        FROM learning_directory_catalog_items
        WHERE id = :item_id
          AND is_active IS TRUE
          [AND item_type = :expected_type]
        FOR KEY SHARE;
        """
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
        SELECT id, parent_id, name, item_type
        FROM learning_directory_catalog_items
        WHERE id IN (:catalog_ids...) AND is_active IS TRUE;
        """
        if not catalog_ids:
            return {}

        items_stmt = (
            sa.select(CatalogItemModel)
            .where(
                CatalogItemModel.id.in_(catalog_ids),
                CatalogItemModel.is_active.is_(True),
            )
            .with_for_update(read=True, key_share=True)
        )
        items = tuple((await session.scalars(items_stmt)).all())
        if not items:
            return {}

        items_map: dict[UUID, CatalogItemModel] = {model.id: model for model in items}
        parent_ids_to_fetch: set[domain.CatalogItemId] = {
            model.parent_id
            for model in items
            if model.parent_id is not None
            and model.item_type is not domain.CatalogItemType.SUBJECT
        }

        while parent_ids_to_fetch:
            ancestors_stmt = (
                sa.select(CatalogItemModel)
                .where(
                    CatalogItemModel.id.in_(parent_ids_to_fetch),
                    CatalogItemModel.is_active.is_(True),
                )
                .with_for_update(read=True, key_share=True)
            )
            ancestors = tuple((await session.scalars(ancestors_stmt)).all())
            new_parents: set[domain.CatalogItemId] = set()
            for a in ancestors:
                items_map[a.id] = a
                if (
                    a.parent_id is not None
                    and a.item_type is not domain.CatalogItemType.SUBJECT
                    and a.parent_id not in items_map
                ):
                    new_parents.add(a.parent_id)
            parent_ids_to_fetch = new_parents

        result: dict[UUID, CatalogItemDetails] = {}
        for req_id in catalog_ids:
            item = items_map.get(req_id)
            if item is None:
                continue

            if item.item_type is domain.CatalogItemType.SUBJECT:
                subject_name = item.name
            else:
                curr: CatalogItemModel | None = item
                subject_name = None
                while curr is not None and curr.parent_id is not None:
                    curr = items_map.get(curr.parent_id)
                    if (
                        curr is not None
                        and curr.item_type is domain.CatalogItemType.SUBJECT
                    ):
                        subject_name = curr.name
                        break

            result[req_id] = CatalogItemDetails(
                catalog_id=req_id,
                name=item.name,
                subject_name=subject_name,
                item_type=item.item_type.value,
            )

        return result


class PostgresCurriculumLookup:
    async def is_selectable(self, session: AsyncSession, curriculum_id: UUID) -> bool:
        """
        SELECT id
        FROM learning_directory_curricula
        WHERE id = :curriculum_id
          AND is_active IS TRUE;
        """
        value = await session.scalar(
            sa.select(CurriculumModel.id).where(
                CurriculumModel.id == curriculum_id,
                CurriculumModel.is_active.is_(True),
            )
        )
        return value is not None

    async def exists(self, session: AsyncSession, curriculum_id: UUID) -> bool:
        """
        SELECT id
        FROM learning_directory_curricula
        WHERE id = :curriculum_id;
        """
        value = await session.scalar(
            sa.select(CurriculumModel.id).where(CurriculumModel.id == curriculum_id)
        )
        return value is not None

    async def curriculum_ids_for_active_grades(
        self, session: AsyncSession, grade_ids: frozenset[UUID]
    ) -> frozenset[UUID] | None:
        """
        SELECT id
        FROM learning_directory_grades
        WHERE id IN (:grade_ids...)
          AND is_active IS TRUE;

        -- If all grades are active:
        SELECT id
        FROM learning_directory_curricula
        WHERE grade_id IN (:grade_ids...);
        """
        if not grade_ids:
            return frozenset()

        active_grade_ids = frozenset(
            UUID(str(value))
            for value in (
                await session.scalars(
                    sa.select(GradeModel.id).where(
                        GradeModel.id.in_(grade_ids),
                        GradeModel.is_active.is_(True),
                    )
                )
            ).all()
        )
        if active_grade_ids != grade_ids:
            return None

        return frozenset(
            UUID(str(value))
            for value in (
                await session.scalars(
                    sa.select(CurriculumModel.id).where(
                        CurriculumModel.grade_id.in_(grade_ids)
                    )
                )
            ).all()
        )

    async def relevant_active_ids(
        self,
        session: AsyncSession,
        curriculum_id: UUID,
        item_ids: frozenset[UUID],
        *,
        allowed_types: frozenset[str] | None = None,
    ) -> frozenset[UUID]:
        """
        -- Checks exists(curriculum_id), then calls _relevant_models():
        SELECT id, parent_id, name, item_type, is_active,
               created_at, updated_at, deleted_at
        FROM learning_directory_catalog_items
        WHERE is_active IS TRUE;

        SELECT catalog_id
        FROM learning_directory_curriculum_catalog_items
        WHERE curriculum_id = :curriculum_id;
        """
        if not item_ids or not await self.exists(session, curriculum_id):
            return frozenset()
        models, relevant_ids = await self._relevant_models(session, curriculum_id)
        allowed = (
            {_to_catalog_item_type(value) for value in allowed_types}
            if allowed_types is not None
            else None
        )
        return frozenset(
            UUID(str(model.id))
            for model in models
            if UUID(str(model.id)) in item_ids
            and model.id in relevant_ids
            and (allowed is None or model.item_type in allowed)
        )

    async def get_academic_context(
        self, session: AsyncSession, curriculum_id: UUID
    ) -> AcademicContextRecord | None:
        stmt = (
            sa.select(GradeModel.ordinal, sa.Nullable(AcademicTrackModel.code))
            .select_from(CurriculumModel)
            .join(GradeModel, CurriculumModel.grade_id == GradeModel.id)
            .outerjoin(
                AcademicTrackModel, CurriculumModel.track_id == AcademicTrackModel.id
            )
            .where(CurriculumModel.id == curriculum_id)
        )
        row = (await session.execute(stmt)).tuples().one_or_none()
        if row is None:
            return None

        ordinal = int(row[0])
        track_val: str | None = row[1].value if row[1] is not None else None
        match track_val:
            case "mathematics" | "experimental_sciences" | "humanities":
                track: AcademicTrack | None = track_val
            case _:
                track = None

        return AcademicContextRecord(grade_ordinal=ordinal, track_code=track)

    async def relevant_active_catalog_items(
        self, session: AsyncSession, curriculum_id: UUID
    ) -> tuple[CatalogItemRecord, ...] | None:
        """
        -- Checks exists(curriculum_id), then calls _relevant_models():
        SELECT id, parent_id, name, item_type, is_active,
               created_at, updated_at, deleted_at
        FROM learning_directory_catalog_items
        WHERE is_active IS TRUE;

        SELECT catalog_id
        FROM learning_directory_curriculum_catalog_items
        WHERE curriculum_id = :curriculum_id;
        """
        if not await self.exists(session, curriculum_id):
            return None
        models, relevant_ids = await self._relevant_models(session, curriculum_id)
        return tuple(
            CatalogItemRecord(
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
            for model in sorted(models, key=lambda item: str(item.id))
            if model.id in relevant_ids
        )

    async def _relevant_models(
        self, session: AsyncSession, curriculum_id: UUID
    ) -> tuple[tuple[CatalogItemModel, ...], frozenset[domain.CatalogItemId]]:
        """
        SELECT id, parent_id, name, item_type, is_active,
               created_at, updated_at, deleted_at
        FROM learning_directory_catalog_items
        WHERE is_active IS TRUE;

        SELECT catalog_id
        FROM learning_directory_curriculum_catalog_items
        WHERE curriculum_id = :curriculum_id;
        """
        models = tuple(
            (
                await session.scalars(
                    sa.select(CatalogItemModel).where(
                        CatalogItemModel.is_active.is_(True)
                    )
                )
            ).all()
        )
        direct_ids = frozenset(
            await session.scalars(
                sa.select(CurriculumCatalogItemModel.catalog_id).where(
                    CurriculumCatalogItemModel.curriculum_id == curriculum_id
                )
            )
        )
        nodes = tuple(
            domain.CurriculumCatalogNode(
                item_id=model.id,
                parent_id=model.parent_id,
            )
            for model in models
        )
        return models, domain.resolve_curriculum_catalog_ids(nodes, direct_ids)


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
