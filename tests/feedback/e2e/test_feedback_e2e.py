import asyncio
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.shared.entrypoint.dependencies import get_session_maker

from .support import ContainerEndpoints


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port
    ENVS.JWT.SECRET_KEY = "feedback-e2e-secret-at-least-32-bytes"

    async def _init_extensions() -> None:
        temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        async with temp_engine.begin() as conn:
            await conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await temp_engine.dispose()

    asyncio.run(_init_extensions())

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    # command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _headers(user_id: UUID, role: identity_domain.PlatformRole) -> dict[str, str]:
    jwt = JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    )
    token = jwt.create_access(
        TokenIdentity(user_id=identity_domain.UserId(user_id), role=role)
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.e2e
def test_feedback_submission_admin_listing_and_openapi(
    feedback_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(feedback_containers)

    async def scenario() -> None:
        admin_id = uuid4()
        user_id = uuid4()
        admin_headers = _headers(admin_id, identity_domain.PlatformRole.ADMIN)
        user_headers = _headers(user_id, identity_domain.PlatformRole.USER)
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                anonymous = await client.post(
                    "/v1/feedback", json={"text": "  Anonymous feedback  "}
                )
                assert anonymous.status_code == 201
                anonymous_data = anonymous.json()["data"]
                assert anonymous_data["text"] == "Anonymous feedback"
                assert anonymous_data["user_id"] is None
                assert UUID(anonymous_data["feedback_id"])
                assert anonymous_data["created_at"].endswith("Z")

                authenticated = await client.post(
                    "/v1/feedback",
                    json={"text": "Authenticated feedback"},
                    headers=user_headers,
                )
                assert authenticated.status_code == 201
                assert authenticated.json()["data"]["user_id"] == str(user_id)

                newest = await client.post(
                    "/v1/feedback", json={"text": "Newest feedback"}
                )
                assert newest.status_code == 201

                assert (
                    await client.post(
                        "/v1/feedback",
                        json={"text": "Invalid token"},
                        headers={"Authorization": "Bearer invalid"},
                    )
                ).status_code == 401
                assert (
                    await client.post("/v1/feedback", json={"text": "   "})
                ).status_code == 422
                assert (
                    await client.post("/v1/feedback", json={"text": "x" * 4001})
                ).status_code == 422

                assert (await client.get("/v1/feedback")).status_code == 401
                assert (
                    await client.get("/v1/feedback", headers=user_headers)
                ).status_code == 403
                assert (
                    await client.get(
                        "/v1/feedback",
                        headers={"Authorization": "Bearer invalid"},
                    )
                ).status_code == 401

                first_page = await client.get(
                    "/v1/feedback",
                    params={"limit": 2},
                    headers=admin_headers,
                )
                assert first_page.status_code == 200
                first_data = first_page.json()["data"]
                assert [item["text"] for item in first_data["items"]] == [
                    "Newest feedback",
                    "Authenticated feedback",
                ]
                assert first_data["next_cursor"] is not None

                second_page = await client.get(
                    "/v1/feedback",
                    params={"limit": 2, "cursor": first_data["next_cursor"]},
                    headers=admin_headers,
                )
                assert second_page.status_code == 200
                second_data = second_page.json()["data"]
                assert [item["text"] for item in second_data["items"]] == [
                    "Anonymous feedback"
                ]
                assert second_data["next_cursor"] is None

                assert (
                    await client.get(
                        "/v1/feedback",
                        params={"cursor": "not-a-cursor"},
                        headers=admin_headers,
                    )
                ).status_code == 400
                assert (
                    await client.get(
                        "/v1/feedback", params={"limit": 0}, headers=admin_headers
                    )
                ).status_code == 422
                assert (
                    await client.get(
                        "/v1/feedback", params={"limit": 101}, headers=admin_headers
                    )
                ).status_code == 422

                openapi = (await client.get("/openapi.json")).json()
                post_responses = openapi["paths"]["/v1/feedback"]["post"][
                    "responses"
                ]
                get_responses = openapi["paths"]["/v1/feedback"]["get"][
                    "responses"
                ]
                assert set(post_responses) == {"201", "401", "422"}
                assert set(get_responses) == {"200", "400", "401", "403", "422"}
        finally:
            app.dependency_overrides.pop(get_session_maker, None)

    asyncio.run(scenario())
