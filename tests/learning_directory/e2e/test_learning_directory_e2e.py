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
from src.modules.learning_directory import domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    LearningDirectoryRepository,
    PostgresCatalogItemLookup,
)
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
) -> LearningDirectoryBootstrapService:
    return LearningDirectoryBootstrapService(
        repo=LearningDirectoryRepository(),
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


@pytest.mark.e2e
def test_directory_reconciliation_etags_and_outbox(
    learning_directory_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(learning_directory_containers)

    async def scenario() -> None:
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client
        bootstrap = _service(session_maker)
        await bootstrap.seed_required_data()

        try:
            initial = await bootstrap.reconcile()
            assert initial.catalog.version == 1
            assert initial.instructors.version == 1
            assert initial.resources.version == 1
            assert initial.catalog.inserted_count == len(domain.CATALOG_ITEM_MANIFEST)
            assert initial.instructors.inserted_count == len(domain.INSTRUCTOR_MANIFEST)
            assert initial.resources.inserted_count == len(domain.RESOURCE_MANIFEST)

            unchanged = await bootstrap.reconcile()
            assert not unchanged.changed
            assert unchanged.catalog.version == 1
            assert unchanged.instructors.version == 1
            assert unchanged.resources.version == 1

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                catalog = await client.get("/v1/learning-directory/catalog-items")
                assert catalog.status_code == 200
                assert catalog.headers["etag"] == '"catalog-items-v1"'
                assert catalog.headers["cache-control"] == "no-cache"
                assert len(catalog.json()) == len(domain.CATALOG_ITEM_MANIFEST)
                assert set(catalog.json()[0]) == {
                    "id",
                    "parent_id",
                    "name",
                    "item_type",
                }
                assert catalog.json()[0]["item_type"] == domain.CatalogItemType.SUBJECT

                instructors = await client.get("/v1/learning-directory/instructors")
                assert instructors.status_code == 200
                assert instructors.headers["etag"] == '"instructors-v1"'
                assert instructors.json() == [
                    {
                        "id": str(domain.INSTRUCTOR_MANIFEST[0].instructor_id),
                        "name": domain.INSTRUCTOR_MANIFEST[0].name,
                        "catalog_ids": sorted(
                            (
                                str(domain.CATALOG_ITEM_MANIFEST[0].item_id),
                                str(domain.CATALOG_ITEM_MANIFEST[4].item_id),
                            )
                        ),
                    }
                ]

                resources = await client.get("/v1/learning-directory/resources")
                assert resources.status_code == 200
                assert resources.headers["etag"] == '"resources-v1"'
                assert resources.json() == sorted(
                    [
                        {
                            "id": str(r.resource_id),
                            "name": r.name,
                        }
                        for r in domain.RESOURCE_MANIFEST
                    ],
                    key=lambda x: x["id"],
                )

                not_modified = await client.get(
                    "/v1/learning-directory/catalog-items",
                    headers={"If-None-Match": 'W/"catalog-items-v1"'},
                )
                assert not_modified.status_code == 304
                assert not not_modified.content
                assert not_modified.headers["etag"] == '"catalog-items-v1"'

                multi_match = await client.get(
                    "/v1/learning-directory/instructors",
                    headers={"If-None-Match": '"instructors-v0", "instructors-v1"'},
                )
                assert multi_match.status_code == 304

                wildcard = await client.get(
                    "/v1/learning-directory/resources",
                    headers={"If-None-Match": "*"},
                )
                assert wildcard.status_code == 304

                stale = await client.get(
                    "/v1/learning-directory/resources",
                    headers={"If-None-Match": '"resources-v0"'},
                )
                assert stale.status_code == 200
                assert (await client.get("/v1/learning-catalog")).status_code == 404

                schema = (await client.get("/openapi.json")).json()
                for path in (
                    "/v1/learning-directory/catalog-items",
                    "/v1/learning-directory/instructors",
                    "/v1/learning-directory/resources",
                ):
                    assert set(schema["paths"][path]["get"]["responses"]) == {
                        "200",
                        "304",
                        "422",
                    }

            leaf = domain.CATALOG_ITEM_MANIFEST[-1]
            renamed_catalog = (
                *domain.CATALOG_ITEM_MANIFEST[:-1],
                replace(leaf, name="کاربردهای مشتق"),
            )
            catalog_changed = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog
            )
            assert catalog_changed.catalog.version == 2
            assert catalog_changed.instructors.version == 1
            assert catalog_changed.resources.version == 1

            instructor = domain.INSTRUCTOR_MANIFEST[0]
            changed_instructors = (
                replace(
                    instructor,
                    catalog_ids=(domain.CATALOG_ITEM_MANIFEST[0].item_id,),
                ),
            )
            instructor_changed = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
            )
            assert instructor_changed.catalog.version == 2
            assert instructor_changed.instructors.version == 2
            assert instructor_changed.resources.version == 1
            assert instructor_changed.instructors.updated_count == 1

            resource = domain.RESOURCE_MANIFEST[0]
            renamed_resources = (replace(resource, name="MIT OpenCourseWare"),)
            resource_changed = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=renamed_resources,
            )
            assert resource_changed.catalog.version == 2
            assert resource_changed.instructors.version == 2
            assert resource_changed.resources.version == 2

            retired = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=(),
            )
            assert retired.resources.version == 3
            assert retired.resources.deleted_count == 1
            restored = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=renamed_resources,
            )
            assert restored.resources.version == 4
            assert restored.resources.restored_count == 1

            invalid_instructor = replace(
                instructor,
                catalog_ids=(domain.CatalogItemId(resource.resource_id),),
            )
            with pytest.raises(domain.InvalidInstructorManifest):
                await bootstrap.reconcile(
                    catalog_manifest=renamed_catalog,
                    instructor_manifest=(invalid_instructor,),
                    resource_manifest=renamed_resources,
                )

            concurrent_catalog = (
                *renamed_catalog[:-1],
                replace(leaf, name="کاربرد مشتق پیشرفته"),
            )
            first, second = await asyncio.gather(
                bootstrap.reconcile(
                    catalog_manifest=concurrent_catalog,
                    instructor_manifest=changed_instructors,
                    resource_manifest=renamed_resources,
                ),
                bootstrap.reconcile(
                    catalog_manifest=concurrent_catalog,
                    instructor_manifest=changed_instructors,
                    resource_manifest=renamed_resources,
                ),
            )
            assert sorted((first.catalog.version, second.catalog.version)) == [3, 3]
            assert sum(result.changed for result in (first, second)) == 1

            async with session_maker() as session:
                state = (
                    await session.execute(
                        text(
                            "SELECT catalog_version, instructor_version, "
                            "resource_version FROM learning_directory_state "
                            "WHERE singleton_id = 1"
                        )
                    )
                ).one()
                assert tuple(state) == (3, 2, 4)
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM outbox_events WHERE event_type IN ("
                            "'src.modules.learning_directory.domain.events:"
                            "CatalogItemsReconciled', "
                            "'src.modules.learning_directory.domain.events:"
                            "InstructorsReconciled', "
                            "'src.modules.learning_directory.domain.events:"
                            "ResourcesReconciled')"
                        )
                    )
                    == 9
                )
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM information_schema.tables "
                            "WHERE table_name IN "
                            "('learning_catalog_state', 'learning_catalog_items')"
                        )
                    )
                    == 0
                )

                lookup = PostgresCatalogItemLookup()
                math_id = domain.CATALOG_ITEM_MANIFEST[0].item_id
                subtopic_id = domain.CATALOG_ITEM_MANIFEST[5].item_id

                assert await lookup.is_active(session, math_id)
                assert await lookup.is_active(session, math_id, expected_type="SUBJECT")
                assert not await lookup.is_active(
                    session, math_id, expected_type="SUBTOPIC"
                )
                assert await lookup.is_active(session, subtopic_id)
                assert await lookup.is_active(
                    session, subtopic_id, expected_type="SUBTOPIC"
                )
                assert not await lookup.is_active(
                    session, subtopic_id, expected_type="SUBJECT"
                )

                active_all = await lookup.active_ids(
                    session, frozenset({math_id, subtopic_id})
                )
                assert active_all == frozenset({math_id, subtopic_id})

                active_subjects = await lookup.active_ids(
                    session,
                    frozenset({math_id, subtopic_id}),
                    allowed_types=frozenset({"SUBJECT"}),
                )
                assert active_subjects == frozenset({math_id})

                active_subtopics = await lookup.active_ids(
                    session,
                    frozenset({math_id, subtopic_id}),
                    allowed_types=frozenset({"SUBTOPIC"}),
                )
                assert active_subtopics == frozenset({subtopic_id})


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
