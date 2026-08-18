import asyncio
from uuid import UUID

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from uuid6 import uuid7

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventConsumer, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.taxonomy import application as taxonomy_application
from src.modules.taxonomy.domain import CategoryId
from src.modules.taxonomy.infra import PostgresCategoryRepository, RedisCategoryCache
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
    ENVS.JWT.SECRET_KEY = "taxonomy-e2e-secret-at-least-32-bytes"

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _token(role: identity_domain.PlatformRole) -> str:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(TokenIdentity(user_id=identity_domain.UserId(uuid7()), role=role))


@pytest.mark.e2e
def test_taxonomy_hierarchy_api_lookup_outbox_and_archival(
    taxonomy_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(taxonomy_containers)

    async def scenario() -> None:
        app.dependency_overrides[get_session_maker] = lambda: session_maker

        admin_headers = {
            "Authorization": f"Bearer {_token(identity_domain.PlatformRole.ADMIN)}"
        }
        user_headers = {
            "Authorization": f"Bearer {_token(identity_domain.PlatformRole.USER)}"
        }

        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        cache = RedisCategoryCache(
            redis=redis_client,
            ttl_seconds=ENVS.TAXONOMY.CACHE_TTL_SECONDS,
        )
        app.dependency_overrides[get_redis_client] = lambda: redis_client

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                root = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Programming"},
                    headers=admin_headers,
                )
                assert root.status_code == 201

                root_id = CategoryId(UUID(root.json()["data"]["category_id"]))
                uncategorized_root = await client.get(
                    f"/v1/taxonomy/categories/{root_id}"
                )
                assert uncategorized_root.status_code == 200
                assert uncategorized_root.json()["data"]["has_children"] is False
                assert await redis_client.keys(  # # type: ignore
                    "taxonomy:categories:v1:*"
                )

                duplicate = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": " programming "},
                    headers=admin_headers,
                )
                assert duplicate.status_code == 409

                missing_parent = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Orphan", "parent_id": str(uuid7())},
                    headers=admin_headers,
                )
                assert missing_parent.status_code == 404

                child = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Python", "parent_id": str(root_id)},
                    headers=admin_headers,
                )
                assert child.status_code == 201

                child_id = CategoryId(UUID(child.json()["data"]["category_id"]))
                categorized_root = await client.get(
                    f"/v1/taxonomy/categories/{root_id}"
                )
                assert categorized_root.json()["data"]["has_children"] is True

                grandchild = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "AsyncIO", "parent_id": str(child_id)},
                    headers=admin_headers,
                )
                assert grandchild.status_code == 201
                grandchild_id = CategoryId(
                    UUID(grandchild.json()["data"]["category_id"])
                )

                other_root = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Languages"},
                    headers=admin_headers,
                )
                other_root_id = CategoryId(
                    UUID(other_root.json()["data"]["category_id"])
                )

                same_name_other_branch = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Python", "parent_id": str(other_root_id)},
                    headers=admin_headers,
                )
                assert same_name_other_branch.status_code == 201

                forbidden = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Forbidden"},
                    headers=user_headers,
                )
                assert forbidden.status_code == 403

                renamed = await client.patch(
                    f"/v1/taxonomy/categories/{root_id}",
                    json={"name": "Software"},
                    headers=admin_headers,
                )
                assert renamed.status_code == 200
                renamed_detail = await client.get(f"/v1/taxonomy/categories/{root_id}")
                assert renamed_detail.json()["data"]["name"] == "Software"

                roots = await client.get("/v1/taxonomy/categories")
                assert roots.status_code == 200
                assert {item["name"] for item in roots.json()["data"]["items"]} == {
                    "Languages",
                    "Software",
                }
                children = await client.get(
                    "/v1/taxonomy/categories", params={"parent_id": str(root_id)}
                )
                assert children.json()["data"]["items"][0]["name"] == "Python"
                assert children.json()["data"]["items"][0]["has_children"] is True

                query = taxonomy_application.CategoryQueryService(
                    repo=PostgresCategoryRepository(),
                    session_maker=session_maker,
                    cache=cache,
                )
                assert await query.active_category_ids(
                    frozenset({root_id, child_id, grandchild_id})
                ) == frozenset({root_id, child_id, grandchild_id})

                old_generation = await cache.generation()
                assert old_generation is not None
                await cache.invalidate()
                await cache.put_if_current(old_generation, "fence", b"stale")
                assert await cache.get(old_generation, "fence") is None

                archive = await client.post(
                    f"/v1/taxonomy/categories/{root_id}/archive",
                    headers=admin_headers,
                )
                assert archive.status_code == 200
                assert archive.json()["data"]["archived_count"] == 3
                assert (
                    await client.get(f"/v1/taxonomy/categories/{child_id}")
                ).status_code == 404
                assert await query.active_category_ids(
                    frozenset({root_id, child_id, grandchild_id, other_root_id})
                ) == frozenset({other_root_id})
                archived_parent = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Too late", "parent_id": str(child_id)},
                    headers=admin_headers,
                )
                assert archived_parent.status_code == 409

                race_root = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Race root"},
                    headers=admin_headers,
                )
                race_root_id = CategoryId(UUID(race_root.json()["data"]["category_id"]))
                race_child = await client.post(
                    "/v1/taxonomy/categories",
                    json={"name": "Race child", "parent_id": str(race_root_id)},
                    headers=admin_headers,
                )
                race_child_id = CategoryId(
                    UUID(race_child.json()["data"]["category_id"])
                )
                create_result, archive_result = await asyncio.gather(
                    client.post(
                        "/v1/taxonomy/categories",
                        json={
                            "name": "Concurrent child",
                            "parent_id": str(race_child_id),
                        },
                        headers=admin_headers,
                    ),
                    client.post(
                        f"/v1/taxonomy/categories/{race_root_id}/archive",
                        headers=admin_headers,
                    ),
                )
                assert create_result.status_code in {201, 409}
                assert archive_result.status_code == 200

                unavailable_redis = Redis.from_url(  # # type: ignore
                    "redis://127.0.0.1:1",
                    decode_responses=False,
                    socket_connect_timeout=0.05,
                )
                app.dependency_overrides[get_redis_client] = lambda: unavailable_redis
                try:
                    redisless_read = await client.get(
                        f"/v1/taxonomy/categories/{other_root_id}"
                    )
                    assert redisless_read.status_code == 200
                    redisless_command = await client.post(
                        "/v1/taxonomy/categories",
                        json={"name": "Redisless"},
                        headers=admin_headers,
                    )
                    assert redisless_command.status_code == 201
                finally:
                    app.dependency_overrides[get_redis_client] = lambda: redis_client
                    await unavailable_redis.aclose()

            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM taxonomy_categories AS child "
                            "JOIN taxonomy_categories AS parent ON parent.id = child.parent_id "
                            "WHERE child.status = 'ACTIVE' AND parent.status = 'ARCHIVED'"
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
                batch_size=50,
                lease_seconds=30,
                retry_policy=RetryPolicy(
                    max_attempts=1,
                    base_delay_seconds=0.01,
                    backoff_multiplier=2,
                    max_delay_seconds=0.1,
                    jitter_ratio=0,
                ),
            )
            result = await consumer.run_once()
            assert result.dead_lettered_events == 0
            assert result.completed_deliveries >= 1

            refreshed_roots = await query.list_children(parent_id=None)
            assert "Redisless" in {item.name for item in refreshed_roots.items}

            payload_keys = await redis_client.keys(  # # type: ignore
                "taxonomy:categories:v1:*"
            )
            assert payload_keys

            payload_ttl = await redis_client.ttl(payload_keys[-1])
            assert 0 < payload_ttl <= ENVS.TAXONOMY.CACHE_TTL_SECONDS
            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type LIKE '%taxonomy.domain.events%'"
                        )
                    )
                    >= 13
                )
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
