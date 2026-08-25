from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.events import OutboxWriter

from .. import domain
from ..infra.repository import LearningCatalogRepository
from .models import CatalogReconciliationResult


class LearningCatalogBootstrapService:
    def __init__(
        self,
        *,
        repo: LearningCatalogRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer

    async def reconcile(
        self,
        manifest: tuple[
            domain.CatalogManifestItem, ...
        ] = domain.LEARNING_CATALOG_MANIFEST,
    ) -> CatalogReconciliationResult:
        desired = domain.validate_manifest(manifest)
        desired_by_id = {item.item_id: item for item in desired}
        now = datetime.now(UTC)

        async with self._session_maker.begin() as session:
            version = await self._repo.lock_version(session)
            existing = await self._repo.all_items(session)
            existing_by_id = {item.item_id: item for item in existing}

            for item in desired:
                stored = existing_by_id.get(item.item_id)
                if stored is not None and stored.parent_id != item.parent_id:
                    raise domain.CatalogStructureChanged(str(item.item_id))

            inserted = tuple(
                item for item in desired if item.item_id not in existing_by_id
            )
            renamed = tuple(
                item
                for item in desired
                if (stored := existing_by_id.get(item.item_id)) is not None
                and stored.name != item.name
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
                item.item_id: item for item in (*inserted, *renamed, *restored)
            }
            if changed_by_id:
                await self._repo.upsert_manifest_items(
                    session, tuple(changed_by_id.values()), at=now
                )
            if deleted:
                await self._repo.soft_delete(
                    session, tuple(item.item_id for item in deleted), at=now
                )

            revision = domain.CatalogRevision(version=version)
            revision.record_reconciliation(
                inserted_count=len(inserted),
                renamed_count=len(renamed),
                restored_count=len(restored),
                deleted_count=len(deleted),
                at=now,
            )
            if revision.events:
                await self._repo.update_version(session, revision.version, at=now)
                await self._outbox_writer.write(
                    session=session,
                    events=revision.collect_events(),
                    schema_version=1,
                )

        return CatalogReconciliationResult(
            version=revision.version,
            inserted_count=len(inserted),
            renamed_count=len(renamed),
            restored_count=len(restored),
            deleted_count=len(deleted),
        )
