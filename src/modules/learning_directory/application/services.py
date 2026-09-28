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
    ) -> DirectoryReconciliationResult:
        desired_catalog = domain.validate_catalog_manifest(catalog_manifest)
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
            events = [
                *catalog_revision.collect_events(),
                *instructor_revision.collect_events(),
                *resource_revision.collect_events(),
            ]
            if events:
                await self._repo.update_versions(
                    session,
                    DirectoryVersions(
                        catalog=catalog_revision.version,
                        instructors=instructor_revision.version,
                        resources=resource_revision.version,
                    ),
                    at=now,
                )
                await self._outbox_writer.write(
                    session=session,
                    events=events,
                    schema_version=1,
                )

        return DirectoryReconciliationResult(
            catalog=catalog_result,
            instructors=instructor_result,
            resources=resource_result,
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
