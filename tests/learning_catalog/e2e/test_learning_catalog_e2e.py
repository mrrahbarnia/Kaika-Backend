import asyncio
from dataclasses import replace

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.learning_catalog import domain
from src.modules.learning_catalog.application import LearningCatalogBootstrapService
from src.modules.learning_catalog.infra import LearningCatalogRepository
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from .support import ContainerEndpoints


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _service(
    session_maker: async_sessionmaker[AsyncSession],
) -> LearningCatalogBootstrapService:
    return LearningCatalogBootstrapService(
        repo=LearningCatalogRepository(),
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


@pytest.mark.e2e
def test_catalog_reconciliation_etag_and_outbox(
    learning_catalog_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(learning_catalog_containers)

    async def scenario() -> None:
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client
        bootstrap = _service(session_maker)

        try:
            initial = await bootstrap.reconcile()
            assert initial.version == 1
            assert initial.inserted_count == len(domain.LEARNING_CATALOG_MANIFEST)

            unchanged = await bootstrap.reconcile()
            assert unchanged.version == 1
            assert not unchanged.changed

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                response = await client.get("/v1/learning-catalog")
                assert response.status_code == 200
                assert response.headers["etag"] == '"catalog-v1"'
                assert response.headers["cache-control"] == "no-cache"
                assert len(response.json()) == len(domain.LEARNING_CATALOG_MANIFEST)
                assert set(response.json()[0]) == {"id", "parent_id", "name"}

                not_modified = await client.get(
                    "/v1/learning-catalog",
                    headers={"If-None-Match": 'W/"catalog-v1"'},
                )
                assert not_modified.status_code == 304
                assert not not_modified.content
                assert not_modified.headers["etag"] == '"catalog-v1"'

                stale = await client.get(
                    "/v1/learning-catalog",
                    headers={"If-None-Match": '"catalog-v0"'},
                )
                assert stale.status_code == 200

            leaf = domain.LEARNING_CATALOG_MANIFEST[-1]
            renamed_manifest = (
                *domain.LEARNING_CATALOG_MANIFEST[:-1],
                replace(leaf, name="کاربردهای مشتق"),
            )
            renamed = await bootstrap.reconcile(renamed_manifest)
            assert renamed.version == 2
            assert renamed.renamed_count == 1

            deleted = await bootstrap.reconcile(renamed_manifest[:-1])
            assert deleted.version == 3
            assert deleted.deleted_count == 1

            restored = await bootstrap.reconcile(renamed_manifest)
            assert restored.version == 4
            assert restored.restored_count == 1

            moved_item = replace(
                renamed_manifest[2], parent_id=renamed_manifest[0].item_id
            )
            changed_structure = (
                *renamed_manifest[:2],
                moved_item,
                *renamed_manifest[3:],
            )
            with pytest.raises(domain.CatalogStructureChanged):
                await bootstrap.reconcile(changed_structure)

            concurrent_manifest = (
                *renamed_manifest[:-1],
                replace(leaf, name="کاربرد مشتق پیشرفته"),
            )
            first, second = await asyncio.gather(
                bootstrap.reconcile(concurrent_manifest),
                bootstrap.reconcile(concurrent_manifest),
            )
            assert sorted((first.version, second.version)) == [5, 5]
            assert sum(result.changed for result in (first, second)) == 1

            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT version FROM learning_catalog_state WHERE singleton_id = 1"
                        )
                    )
                    == 5
                )
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type LIKE '%LearningCatalogReconciled'"
                        )
                    )
                    == 5
                )
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM information_schema.table_constraints tc "
                            "JOIN information_schema.constraint_column_usage ccu "
                            "ON ccu.constraint_name = tc.constraint_name "
                            "WHERE tc.constraint_type = 'FOREIGN KEY' "
                            "AND tc.table_name = 'study_sessions_v2' "
                            "AND ccu.table_name = 'learning_catalog_items'"
                        )
                    )
                    == 0
                )

            load_handler_modules()
            consumer = EventConsumer(
                repo=PostgresEventRepo(),
                session_maker=session_maker,
                redis_client=redis_client,
                registry=DEFAULT_REGISTRY,
                batch_size=100,
                lease_seconds=30,
                retry_policy=RetryPolicy(
                    max_attempts=2,
                    base_delay_seconds=0.01,
                    backoff_multiplier=2,
                    max_delay_seconds=0.1,
                    jitter_ratio=0,
                ),
            )
            result = await consumer.run_once()
            assert result.dead_lettered_events == 0
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
