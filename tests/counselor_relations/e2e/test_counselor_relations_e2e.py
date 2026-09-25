import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_identity_session_maker,
)
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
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
    command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _jwt() -> JWT:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    )


def _headers(user_id: UUID, role: identity_domain.PlatformRole) -> dict[str, str]:
    token = _jwt().create_access(
        TokenIdentity(user_id=identity_domain.UserId(user_id), role=role)
    )
    return {"Authorization": f"Bearer {token}"}


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    phone_number: str,
    role: identity_domain.PlatformRole,
    status: identity_domain.AccountStatus = identity_domain.AccountStatus.ACTIVE,
) -> None:
    now = datetime.now(UTC)
    async with session_maker.begin() as session:
        await session.execute(
            sa.insert(AccountModel).values(
                {
                    AccountModel.id: identity_domain.UserId(user_id),
                    AccountModel.hashed_password: "unused-password-hash",
                    AccountModel.phone_number: phone_number,
                    AccountModel.role: role,
                    AccountModel.status: status,
                    AccountModel.created_at: now,
                    AccountModel.updated_at: now,
                }
            )
        )
        await session.execute(
            sa.insert(ProfileModel).values(
                {
                    ProfileModel.user_id: identity_domain.UserId(user_id),
                    ProfileModel.first_name: f"First-{str(user_id)[:6]}",
                    ProfileModel.last_name: f"Last-{str(user_id)[:6]}",
                    ProfileModel.invitation_code: str(user_id)
                    .replace("-", "")[:12]
                    .upper(),
                    ProfileModel.invited_by_user_id: None,
                }
            )
        )


@pytest.mark.e2e
def test_identity_lookup_and_counselor_relation_workflows(
    counselor_relations_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(counselor_relations_containers)

    async def scenario() -> None:
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_identity_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client

        counselor_one, counselor_two, admin = uuid4(), uuid4(), uuid4()
        student, rejected_student, race_student = uuid4(), uuid4(), uuid4()
        admin_student = uuid4()
        pending_student = uuid4()
        users = (
            (counselor_one, "+989120000001", identity_domain.PlatformRole.COUNSELOR),
            (counselor_two, "+989120000002", identity_domain.PlatformRole.COUNSELOR),
            (admin, "+989120000003", identity_domain.PlatformRole.ADMIN),
            (student, "+989120000004", identity_domain.PlatformRole.USER),
            (rejected_student, "+989120000005", identity_domain.PlatformRole.USER),
            (race_student, "+989120000006", identity_domain.PlatformRole.USER),
            (admin_student, "+989120000008", identity_domain.PlatformRole.USER),
        )
        for user_id, phone_number, role in users:
            await _seed_user(
                session_maker,
                user_id=user_id,
                phone_number=phone_number,
                role=role,
            )
        await _seed_user(
            session_maker,
            user_id=pending_student,
            phone_number="+989120000007",
            role=identity_domain.PlatformRole.USER,
            status=identity_domain.AccountStatus.PENDING_ACTIVATION,
        )

        counselor_one_headers = _headers(
            counselor_one, identity_domain.PlatformRole.COUNSELOR
        )
        counselor_two_headers = _headers(
            counselor_two, identity_domain.PlatformRole.COUNSELOR
        )
        admin_headers = _headers(admin, identity_domain.PlatformRole.ADMIN)
        student_headers = _headers(student, identity_domain.PlatformRole.USER)
        rejected_headers = _headers(rejected_student, identity_domain.PlatformRole.USER)
        race_headers = _headers(race_student, identity_domain.PlatformRole.USER)
        admin_student_headers = _headers(
            admin_student, identity_domain.PlatformRole.USER
        )

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                lookup = await client.post(
                    "/v1/users/lookup",
                    headers=counselor_one_headers,
                    json={"phone_number": "09120000004"},
                )
                assert lookup.status_code == 200
                assert lookup.json()["data"]["user_id"] == str(student)
                assert set(lookup.json()["data"]) == {
                    "user_id",
                    "first_name",
                    "last_name",
                }
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=admin_headers,
                        json={"phone_number": "+989120000004"},
                    )
                ).status_code == 200
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=student_headers,
                        json={"phone_number": "+989120000004"},
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=counselor_one_headers,
                        json={"phone_number": "+989120000007"},
                    )
                ).status_code == 404
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=counselor_one_headers,
                        json={"phone_number": "invalid"},
                    )
                ).status_code == 400

                unassigned_counselor = await client.get(
                    "/v1/counselor-relations/counselor",
                    headers=student_headers,
                )
                assert unassigned_counselor.status_code == 200
                assert unassigned_counselor.json()["data"] == {
                    "has_counselor": False,
                    "counselor_id": None,
                    "assigned_at": None,
                }
                forbidden_counselor = await client.get(
                    "/v1/counselor-relations/counselor",
                    headers=counselor_one_headers,
                )
                assert forbidden_counselor.status_code == 403
                unauthorized_counselor = await client.get(
                    "/v1/counselor-relations/counselor",
                )
                assert unauthorized_counselor.status_code == 401

                assert (
                    await client.post(
                        "/v1/counselor-relations/invitations",
                        headers=student_headers,
                        json={"student_user_id": str(admin_student)},
                    )
                ).status_code == 403
                assert (
                    await client.get(
                        "/v1/counselor-relations/invitations/sent",
                        headers=student_headers,
                    )
                ).status_code == 403

                admin_invitation = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=admin_headers,
                    json={"student_user_id": str(admin_student)},
                )
                assert admin_invitation.status_code == 201
                assert admin_invitation.json()["data"]["counselor_id"] == str(admin)
                admin_invitation_id = admin_invitation.json()["data"]["invitation_id"]

                admin_sent = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=admin_headers,
                )
                assert admin_sent.status_code == 200
                assert [
                    item["invitation_id"] for item in admin_sent.json()["data"]["items"]
                ] == [admin_invitation_id]

                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{admin_invitation_id}/accept",
                        headers=admin_student_headers,
                    )
                ).status_code == 200
                admin_students = await client.get(
                    "/v1/counselor-relations/students", headers=admin_headers
                )
                assert admin_students.status_code == 200
                assert [
                    item["student_id"]
                    for item in admin_students.json()["data"]["items"]
                ] == [str(admin_student)]

                assert (
                    app.openapi()["paths"]["/v1/counselor-relations/invitations"][
                        "post"
                    ]["responses"]["403"]["description"]
                    == "A counselor or administrator account is required."
                )
                assert (
                    app.openapi()["paths"]["/v1/counselor-relations/invitations/sent"][
                        "get"
                    ]["responses"]["403"]["description"]
                    == "A counselor or administrator account is required."
                )

                first = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=counselor_one_headers,
                    json={"student_user_id": str(student)},
                )
                assert first.status_code == 201
                first_id = first.json()["data"]["invitation_id"]
                duplicate = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=counselor_one_headers,
                    json={"student_user_id": str(student)},
                )
                assert duplicate.status_code == 409
                second = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=counselor_two_headers,
                    json={"student_user_id": str(student)},
                )
                assert second.status_code == 201
                second_id = second.json()["data"]["invitation_id"]

                sent = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=counselor_one_headers,
                )
                received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=student_headers,
                )
                assert sent.status_code == 200
                assert len(sent.json()["data"]["items"]) == 1
                assert len(received.json()["data"]["items"]) == 2

                decisions = await asyncio.gather(
                    client.post(
                        f"/v1/counselor-relations/invitations/{first_id}/accept",
                        headers=student_headers,
                    ),
                    client.post(
                        f"/v1/counselor-relations/invitations/{second_id}/accept",
                        headers=student_headers,
                    ),
                )
                assert sorted(response.status_code for response in decisions) == [
                    200,
                    409,
                ]
                assert (
                    await client.get(
                        "/v1/counselor-relations/invitations/received",
                        headers=student_headers,
                    )
                ).json()["data"]["items"] == []

                assigned_counselor_resp = await client.get(
                    "/v1/counselor-relations/counselor",
                    headers=student_headers,
                )
                assert assigned_counselor_resp.status_code == 200
                assigned_data = assigned_counselor_resp.json()["data"]
                assert assigned_data["has_counselor"] is True
                assert assigned_data["counselor_id"] in (
                    str(counselor_one),
                    str(counselor_two),
                )
                assert assigned_data["assigned_at"] is not None

                assigned_counts: list[int] = []
                for headers in (counselor_one_headers, counselor_two_headers):
                    response = await client.get(
                        "/v1/counselor-relations/students", headers=headers
                    )
                    assert response.status_code == 200
                    assigned_counts.append(len(response.json()["data"]["items"]))
                assert sorted(assigned_counts) == [0, 1]
                assert (
                    await client.post(
                        "/v1/counselor-relations/invitations",
                        headers=counselor_one_headers,
                        json={"student_user_id": str(student)},
                    )
                ).status_code == 409

                rejected = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=counselor_one_headers,
                    json={"student_user_id": str(rejected_student)},
                )
                rejected_id = rejected.json()["data"]["invitation_id"]
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{rejected_id}/reject",
                        headers=rejected_headers,
                    )
                ).status_code == 200

                rejected_counselor_resp = await client.get(
                    "/v1/counselor-relations/counselor",
                    headers=rejected_headers,
                )
                assert rejected_counselor_resp.status_code == 200
                assert rejected_counselor_resp.json()["data"] == {
                    "has_counselor": False,
                    "counselor_id": None,
                    "assigned_at": None,
                }

                assert (
                    await client.post(
                        "/v1/counselor-relations/invitations",
                        headers=counselor_one_headers,
                        json={"student_user_id": str(rejected_student)},
                    )
                ).status_code == 201

                race_first = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=counselor_one_headers,
                    json={"student_user_id": str(race_student)},
                )
                race_first_id = race_first.json()["data"]["invitation_id"]
                invite_result, accept_result = await asyncio.gather(
                    client.post(
                        "/v1/counselor-relations/invitations",
                        headers=counselor_two_headers,
                        json={"student_user_id": str(race_student)},
                    ),
                    client.post(
                        f"/v1/counselor-relations/invitations/{race_first_id}/accept",
                        headers=race_headers,
                    ),
                )
                assert accept_result.status_code == 200
                assert invite_result.status_code in (201, 409)
                race_inbox = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=race_headers,
                )
                assert race_inbox.json()["data"]["items"] == []

            async with session_maker() as session:
                outbox_count = await session.scalar(
                    sa.text(
                        "SELECT count(*) FROM outbox_events "
                        "WHERE event_type LIKE '%counselor_relations%'"
                    )
                )
                assert outbox_count is not None and outbox_count >= 8
                identity_foreign_keys = await session.scalar(
                    sa.text(
                        "SELECT count(*) FROM information_schema.table_constraints tc "
                        "JOIN information_schema.constraint_column_usage ccu "
                        "ON ccu.constraint_name = tc.constraint_name "
                        "WHERE tc.constraint_type = 'FOREIGN KEY' "
                        "AND tc.table_name LIKE 'counselor_relation_%' "
                        "AND ccu.table_name LIKE 'identity_%'"
                    )
                )
                assert identity_foreign_keys == 0
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
