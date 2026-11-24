from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.const import DBLock

from .. import domain
from ..infra.repository import (
    DirectoryVersions,
    LearningDirectoryRepository,
)
from .interfaces import AcademicContextRecord, AcademicTrack
from .models import DatasetReconciliationResult, DirectoryReconciliationResult


class LearningDirectoryBootstrapService:
    def __init__(
        self,
        *,
        repo: LearningDirectoryRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def seed_required_data(self) -> bool:
        async with self._session_maker.begin() as session:
            return await self._repo.add_state_if_missing(session, at=datetime.now(UTC))

    async def reconcile(
        self,
        *,
        catalog_manifest: tuple[domain.CatalogManifestItem, ...],
        instructor_manifest: tuple[domain.InstructorManifestItem, ...],
        resource_manifest: tuple[domain.ResourceManifestItem, ...],
        academic_manifest: domain.AcademicStructureManifest,
    ) -> DirectoryReconciliationResult:
        desired_catalog = domain.validate_catalog_manifest(catalog_manifest)
        desired_academic = domain.validate_academic_structure_manifest(
            academic_manifest, catalog_items=desired_catalog
        )
        desired_instructors = domain.validate_instructor_manifest(
            instructor_manifest, catalog_items=desired_catalog
        )
        desired_resources = domain.validate_resource_manifest(resource_manifest)
        now = datetime.now(UTC)

        async with self._session_maker.begin() as session:
            versions = await self._repo.lock_versions(
                session, db_lock=DBLock(is_active=True, timeout_second=1)
            )
            catalog_result, catalog_revision = await self._reconcile_catalog(
                session, desired_catalog, version=versions.catalog, at=now
            )
            instructor_result, instructor_revision = await self._reconcile_instructors(
                session,
                desired_instructors,
                version=versions.instructors,
                at=now,
            )
            resource_result, resource_revision = await self._reconcile_resources(
                session, desired_resources, version=versions.resources, at=now
            )
            academic_result, academic_revision = await self._reconcile_academic(
                session, desired_academic, version=versions.academic, at=now
            )
            if any(
                result.changed
                for result in (
                    catalog_result,
                    instructor_result,
                    resource_result,
                    academic_result,
                )
            ):
                await self._repo.update_versions(
                    session,
                    DirectoryVersions(
                        catalog=catalog_revision.version,
                        instructors=instructor_revision.version,
                        resources=resource_revision.version,
                        academic=academic_revision.version,
                    ),
                    at=now,
                )

        return DirectoryReconciliationResult(
            catalog=catalog_result,
            instructors=instructor_result,
            resources=resource_result,
            academic=academic_result,
        )

    async def _reconcile_academic(
        self,
        session: AsyncSession,
        desired: domain.AcademicStructureManifest,
        *,
        version: int,
        at: datetime,
    ) -> tuple[DatasetReconciliationResult, domain.AcademicStructureRevision]:
        existing_mapping = await self._repo.all_curriculum_catalog_items(session)
        changed_curricula = tuple(
            item
            for item in desired.curricula
            if existing_mapping.get(item.curriculum_id, ())
            != tuple(sorted(item.catalog_ids, key=str))
        )
        if changed_curricula:
            await self._repo.replace_curriculum_catalog_items(
                session, changed_curricula
            )

        updated_count = len(changed_curricula)
        revision = domain.AcademicStructureRevision(version=version)
        revision.record_reconciliation(
            inserted_count=0,
            updated_count=updated_count,
            restored_count=0,
            deleted_count=0,
            at=at,
        )
        return (
            DatasetReconciliationResult(
                version=revision.version,
                inserted_count=0,
                updated_count=updated_count,
                restored_count=0,
                deleted_count=0,
            ),
            revision,
        )

    async def _reconcile_catalog(
        self,
        session: AsyncSession,
        desired: tuple[domain.CatalogManifestItem, ...],
        *,
        version: int,
        at: datetime,
    ) -> tuple[DatasetReconciliationResult, domain.CatalogRevision]:
        existing = await self._repo.all_catalog_items(session)
        existing_by_id = {item.item_id: item for item in existing}
        desired_by_id = {item.item_id: item for item in desired}
        for item in desired:
            stored = existing_by_id.get(item.item_id)
            if stored is not None and stored.parent_id != item.parent_id:
                raise domain.CatalogStructureChanged(str(item.item_id))

        inserted = tuple(item for item in desired if item.item_id not in existing_by_id)
        updated = tuple(
            item
            for item in desired
            if (stored := existing_by_id.get(item.item_id)) is not None
            and (stored.name != item.name or stored.item_type is not item.item_type)
        )
        restored = tuple(
            item
            for item in desired
            if (stored := existing_by_id.get(item.item_id)) is not None
            and not stored.is_active
        )
        deleted = tuple(
            item
            for item in existing
            if item.is_active and item.item_id not in desired_by_id
        )
        changed_by_id = {
            item.item_id: item for item in (*inserted, *updated, *restored)
        }
        if changed_by_id:
            await self._repo.upsert_catalog_items(
                session, tuple(changed_by_id.values()), at=at
            )
        if deleted:
            await self._repo.soft_delete_catalog_items(
                session, tuple(item.item_id for item in deleted), at=at
            )

        revision = domain.CatalogRevision(version=version)
        revision.record_reconciliation(
            inserted_count=len(inserted),
            updated_count=len(updated),
            restored_count=len(restored),
            deleted_count=len(deleted),
            at=at,
        )
        return self._result(
            revision.version, inserted, updated, restored, deleted
        ), revision

    async def _reconcile_instructors(
        self,
        session: AsyncSession,
        desired: tuple[domain.InstructorManifestItem, ...],
        *,
        version: int,
        at: datetime,
    ) -> tuple[DatasetReconciliationResult, domain.InstructorRevision]:
        existing = await self._repo.all_instructors(session)
        existing_by_id = {item.instructor_id: item for item in existing}
        desired_by_id = {item.instructor_id: item for item in desired}
        inserted = tuple(
            item for item in desired if item.instructor_id not in existing_by_id
        )
        updated = tuple(
            item
            for item in desired
            if (stored := existing_by_id.get(item.instructor_id)) is not None
            and (
                stored.name != item.name
                or stored.catalog_ids != tuple(sorted(item.catalog_ids, key=str))
            )
        )
        restored = tuple(
            item
            for item in desired
            if (stored := existing_by_id.get(item.instructor_id)) is not None
            and not stored.is_active
        )
        deleted = tuple(
            item
            for item in existing
            if item.is_active and item.instructor_id not in desired_by_id
        )
        changed_by_id = {
            item.instructor_id: item for item in (*inserted, *updated, *restored)
        }
        changed = tuple(changed_by_id.values())
        if changed:
            await self._repo.upsert_instructors(session, changed, at=at)
            await self._repo.replace_instructor_catalog_items(session, changed)
        if deleted:
            await self._repo.soft_delete_instructors(
                session, tuple(item.instructor_id for item in deleted), at=at
            )

        revision = domain.InstructorRevision(version=version)
        revision.record_reconciliation(
            inserted_count=len(inserted),
            updated_count=len(updated),
            restored_count=len(restored),
            deleted_count=len(deleted),
            at=at,
        )
        return self._result(
            revision.version, inserted, updated, restored, deleted
        ), revision

    async def _reconcile_resources(
        self,
        session: AsyncSession,
        desired: tuple[domain.ResourceManifestItem, ...],
        *,
        version: int,
        at: datetime,
    ) -> tuple[DatasetReconciliationResult, domain.ResourceRevision]:
        existing = await self._repo.all_resources(session)
        existing_by_id = {item.resource_id: item for item in existing}
        desired_by_id = {item.resource_id: item for item in desired}
        inserted = tuple(
            item for item in desired if item.resource_id not in existing_by_id
        )
        updated = tuple(
            item
            for item in desired
            if (stored := existing_by_id.get(item.resource_id)) is not None
            and stored.name != item.name
        )
        restored = tuple(
            item
            for item in desired
            if (stored := existing_by_id.get(item.resource_id)) is not None
            and not stored.is_active
        )
        deleted = tuple(
            item
            for item in existing
            if item.is_active and item.resource_id not in desired_by_id
        )
        changed_by_id = {
            item.resource_id: item for item in (*inserted, *updated, *restored)
        }
        if changed_by_id:
            await self._repo.upsert_resources(
                session, tuple(changed_by_id.values()), at=at
            )
        if deleted:
            await self._repo.soft_delete_resources(
                session, tuple(item.resource_id for item in deleted), at=at
            )

        revision = domain.ResourceRevision(version=version)
        revision.record_reconciliation(
            inserted_count=len(inserted),
            updated_count=len(updated),
            restored_count=len(restored),
            deleted_count=len(deleted),
            at=at,
        )
        return self._result(
            revision.version, inserted, updated, restored, deleted
        ), revision

    @staticmethod
    def _result(
        version: int,
        inserted: tuple[object, ...],
        updated: tuple[object, ...],
        restored: tuple[object, ...],
        deleted: tuple[object, ...],
    ) -> DatasetReconciliationResult:
        return DatasetReconciliationResult(
            version=version,
            inserted_count=len(inserted),
            updated_count=len(updated),
            restored_count=len(restored),
            deleted_count=len(deleted),
        )


class CurriculumLookupService:
    def __init__(
        self,
        repo: LearningDirectoryRepository | None = None,
    ) -> None:
        self._repo = repo if repo is not None else LearningDirectoryRepository()

    async def is_selectable(self, curriculum_id: UUID) -> bool:
        return domain.is_valid_curriculum_id(curriculum_id)

    async def curriculum_ids_for_active_grades(
        self, grade_ids: frozenset[UUID]
    ) -> frozenset[UUID] | None:
        if not grade_ids:
            return frozenset()
        return domain.get_curriculum_ids_for_grades(grade_ids)

    async def get_selectable_curriculum_ids(
        self, student_curriculum_id: UUID
    ) -> frozenset[UUID]:
        return domain.get_selectable_curriculum_ids(student_curriculum_id)

    async def _catalog_nodes_for_curricula(
        self, session: AsyncSession, curriculum_ids: frozenset[UUID]
    ) -> tuple[
        dict[domain.CatalogItemId, domain.CatalogItemNode],
        frozenset[domain.CatalogItemId],
    ]:
        catalog_items = await self._repo.get_active_catalog_items_for_curricula(
            session, curriculum_ids
        )
        nodes_by_id: dict[domain.CatalogItemId, domain.CatalogItemNode] = {
            item.item_id: domain.CatalogItemNode(
                item_id=item.item_id,
                parent_id=item.parent_id,
                item_type=item.item_type,
            )
            for item in catalog_items
        }
        allowed_ids = frozenset(nodes_by_id.keys())

        return nodes_by_id, allowed_ids

    async def valid_section_leaf_ids(
        self,
        session: AsyncSession,
        student_curriculum_id: UUID,
        section_ids: frozenset[UUID],
    ) -> frozenset[UUID]:
        if not section_ids:
            return frozenset()

        curriculum_ids = domain.get_selectable_curriculum_ids(student_curriculum_id)
        if not curriculum_ids:
            return frozenset()

        return await self._repo.valid_section_leaf_ids(
            session, curriculum_ids, section_ids
        )

    async def validate_section_leaves(
        self,
        session: AsyncSession,
        student_curriculum_id: UUID,
        section_ids: frozenset[UUID],
    ) -> bool:
        if not section_ids:
            return True

        curriculum_ids = domain.get_selectable_curriculum_ids(student_curriculum_id)
        if not curriculum_ids:
            return False

        valid_ids = await self._repo.valid_section_leaf_ids(
            session, curriculum_ids, section_ids
        )
        return valid_ids == section_ids

    async def validate_subject_sections(
        self,
        session: AsyncSession,
        curriculum_id: UUID,
        *,
        subject_sections: Mapping[UUID, frozenset[UUID]],
    ) -> bool:
        curriculum_ids = domain.get_selectable_curriculum_ids(curriculum_id)
        if not curriculum_ids:
            return False

        nodes_by_id, allowed_ids = await self._catalog_nodes_for_curricula(
            session, curriculum_ids
        )
        for subject_id, section_ids in subject_sections.items():
            subject_cat_id = domain.CatalogItemId(subject_id)
            if not domain.is_valid_subject(
                nodes_by_id,
                subject_id=subject_cat_id,
                allowed_ids=allowed_ids,
            ):
                return False

            for section_id in section_ids:
                if not domain.is_valid_subject_section(
                    nodes_by_id,
                    subject_id=subject_cat_id,
                    section_id=domain.CatalogItemId(section_id),
                    allowed_ids=allowed_ids,
                ):
                    return False

        return True

    async def get_academic_context(
        self, curriculum_id: UUID
    ) -> AcademicContextRecord | None:
        context = domain.get_academic_context(curriculum_id)
        if context is None:
            return None
        ordinal, track_code_str = context
        match track_code_str:
            case "mathematics" | "experimental_sciences" | "humanities":
                track: AcademicTrack | None = track_code_str
            case _:
                track = None
        return AcademicContextRecord(grade_ordinal=ordinal, track_code=track)
