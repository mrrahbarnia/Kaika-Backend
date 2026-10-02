from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.events import OutboxWriter
from src.shared.const import DBLock

from .. import domain
from ..infra.repository import DirectoryVersions, LearningDirectoryRepository
from .models import DatasetReconciliationResult, DirectoryReconciliationResult


class LearningDirectoryBootstrapService:
    def __init__(
        self,
        *,
        repo: LearningDirectoryRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer

    async def seed_required_data(self) -> bool:
        async with self._session_maker.begin() as session:
            return await self._repo.add_state_if_missing(
                session, at=datetime.now(UTC)
            )

    async def reconcile(
        self,
        *,
        catalog_manifest: tuple[
            domain.CatalogManifestItem, ...
        ] = domain.CATALOG_ITEM_MANIFEST,
        instructor_manifest: tuple[
            domain.InstructorManifestItem, ...
        ] = domain.INSTRUCTOR_MANIFEST,
        resource_manifest: tuple[
            domain.ResourceManifestItem, ...
        ] = domain.RESOURCE_MANIFEST,
        academic_manifest: domain.AcademicStructureManifest = (
            domain.ACADEMIC_STRUCTURE_MANIFEST
        ),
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
            # events = [
            #     *catalog_revision.collect_events(),
            #     *instructor_revision.collect_events(),
            #     *resource_revision.collect_events(),
            #     *academic_revision.collect_events(),
            # ]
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
                # await self._outbox_writer.write(
                #     session=session,
                #     events=events,
                #     schema_version=1,
                # )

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
        existing_stages = await self._repo.all_education_stages(session)
        existing_grades = await self._repo.all_grades(session)
        existing_tracks = await self._repo.all_academic_tracks(session)
        existing_curricula = await self._repo.all_curricula(session)

        stages_by_id = {item.stage_id: item for item in existing_stages}
        grades_by_id = {item.grade_id: item for item in existing_grades}
        tracks_by_id = {item.track_id: item for item in existing_tracks}
        curricula_by_id = {item.curriculum_id: item for item in existing_curricula}

        for grade_item in desired.grades:
            stored_grade = grades_by_id.get(grade_item.grade_id)
            if stored_grade is not None and (
                stored_grade.stage_id != grade_item.stage_id
                or stored_grade.code != grade_item.code
                or stored_grade.ordinal != grade_item.ordinal
            ):
                raise domain.InvalidCurriculumManifest(
                    f"grade structure changed for {grade_item.grade_id}"
                )
        for curriculum_item in desired.curricula:
            stored_curriculum = curricula_by_id.get(curriculum_item.curriculum_id)
            if stored_curriculum is not None and (
                stored_curriculum.grade_id != curriculum_item.grade_id
                or stored_curriculum.track_id != curriculum_item.track_id
            ):
                raise domain.InvalidCurriculumManifest(
                    f"curriculum structure changed for {curriculum_item.curriculum_id}"
                )

        changed_stages = tuple(
            item
            for item in desired.stages
            if (stored_stage := stages_by_id.get(item.stage_id)) is None
            or stored_stage.name != item.name
            or stored_stage.position != item.position
            or stored_stage.code is not item.code
            or not stored_stage.is_active
        )
        changed_grades = tuple(
            item
            for item in desired.grades
            if (stored_grade := grades_by_id.get(item.grade_id)) is None
            or stored_grade.name != item.name
            or stored_grade.position != item.position
            or not stored_grade.is_active
        )
        changed_tracks = tuple(
            item
            for item in desired.tracks
            if (stored_track := tracks_by_id.get(item.track_id)) is None
            or stored_track.name != item.name
            or stored_track.position != item.position
            or stored_track.code is not item.code
            or not stored_track.is_active
        )
        changed_curricula = tuple(
            item
            for item in desired.curricula
            if (stored_curriculum := curricula_by_id.get(item.curriculum_id)) is None
            or stored_curriculum.catalog_ids
            != tuple(sorted(item.catalog_ids, key=str))
            or not stored_curriculum.is_active
        )

        desired_stage_ids = {item.stage_id for item in desired.stages}
        desired_grade_ids = {item.grade_id for item in desired.grades}
        desired_track_ids = {item.track_id for item in desired.tracks}
        desired_curriculum_ids = {item.curriculum_id for item in desired.curricula}
        deleted_stages = tuple(
            item.stage_id
            for item in existing_stages
            if item.is_active and item.stage_id not in desired_stage_ids
        )
        deleted_grades = tuple(
            item.grade_id
            for item in existing_grades
            if item.is_active and item.grade_id not in desired_grade_ids
        )
        deleted_tracks = tuple(
            item.track_id
            for item in existing_tracks
            if item.is_active and item.track_id not in desired_track_ids
        )
        deleted_curricula = tuple(
            item.curriculum_id
            for item in existing_curricula
            if item.is_active and item.curriculum_id not in desired_curriculum_ids
        )

        await self._repo.upsert_education_stages(session, changed_stages, at=at)
        await self._repo.upsert_academic_tracks(session, changed_tracks, at=at)
        await self._repo.upsert_grades(session, changed_grades, at=at)
        await self._repo.upsert_curricula(session, changed_curricula, at=at)
        await self._repo.replace_curriculum_catalog_items(session, changed_curricula)
        await self._repo.soft_delete_academic_items(
            session,
            stage_ids=deleted_stages,
            grade_ids=deleted_grades,
            track_ids=deleted_tracks,
            curriculum_ids=deleted_curricula,
            at=at,
        )

        inserted_count = sum(
            stored is None
            for stored in (
                *(stages_by_id.get(item.stage_id) for item in changed_stages),
                *(grades_by_id.get(item.grade_id) for item in changed_grades),
                *(tracks_by_id.get(item.track_id) for item in changed_tracks),
                *(curricula_by_id.get(item.curriculum_id) for item in changed_curricula),
            )
        )
        restored_count = sum(
            stored is not None and not stored.is_active
            for stored in (
                *(stages_by_id.get(item.stage_id) for item in changed_stages),
                *(grades_by_id.get(item.grade_id) for item in changed_grades),
                *(tracks_by_id.get(item.track_id) for item in changed_tracks),
                *(curricula_by_id.get(item.curriculum_id) for item in changed_curricula),
            )
        )
        changed_count = sum(
            len(items)
            for items in (
                changed_stages,
                changed_grades,
                changed_tracks,
                changed_curricula,
            )
        )
        deleted_count = sum(
            len(items)
            for items in (
                deleted_stages,
                deleted_grades,
                deleted_tracks,
                deleted_curricula,
            )
        )
        updated_count = changed_count - inserted_count - restored_count
        revision = domain.AcademicStructureRevision(version=version)
        revision.record_reconciliation(
            inserted_count=inserted_count,
            updated_count=updated_count,
            restored_count=restored_count,
            deleted_count=deleted_count,
            at=at,
        )
        return (
            DatasetReconciliationResult(
                version=revision.version,
                inserted_count=inserted_count,
                updated_count=updated_count,
                restored_count=restored_count,
                deleted_count=deleted_count,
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
