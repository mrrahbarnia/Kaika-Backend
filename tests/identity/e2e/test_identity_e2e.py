import asyncio
import re
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import UUID

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_identity_session_maker,
)
from src.modules.identity.infra import JWT
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    LearningDirectoryRepository,
    get_bundled_directory_manifests,
)
from src.shared.entrypoint.dependencies import get_redis_client

from .support import ContainerEndpoints

DIRECTORY_MANIFESTS = get_bundled_directory_manifests()

OTP_PATTERN = re.compile(r"Identity OTP for \+989\d{9}: (\d+)")
INVITER_ID = UUID("0198d36d-11d0-7000-8000-000000000001")
INVITATION_CODE = "ABCDEFGH2345"
PROFILE_RESOLVE_FIRST_ID = UUID("0198d36d-11d0-7000-8000-000000000011")
PROFILE_RESOLVE_SECOND_ID = UUID("0198d36d-11d0-7000-8000-000000000012")
PROFILE_RESOLVE_INACTIVE_ID = UUID("0198d36d-11d0-7000-8000-000000000013")
PROFILE_RESOLVE_NO_AVATAR_ID = UUID("0198d36d-11d0-7000-8000-000000000014")
PROFILE_RESOLVE_INCOMPLETE_ID = UUID("0198d36d-11d0-7000-8000-000000000015")
CURRICULUM_LOOKUP_INACTIVE_ID = UUID("0198d36d-11d0-7000-8000-000000000016")
CURRICULUM_LOOKUP_MISSING_ID = UUID("0198d36d-11d0-7000-8000-000000000017")
CURRICULUM_LOOKUP_ADMIN_ID = UUID("0198d36d-11d0-7000-8000-000000000018")


def _url(path: str) -> str:
    return f"{ENVS.FASTAPI.ENDPOINT_PREFIX.rstrip('/')}{path}"


def _provide_redis(redis_client: Redis) -> Redis:
    return redis_client


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port
    ENVS.OTP.SECRET_KEY = "identity-e2e-secret"
    ENVS.OTP.CHALLENGE_COOKIE_SECURE = False
    ENVS.JWT.SECRET_KEY = "identity-e2e-jwt-secret-key-32-bytes"
    ENVS.JWT.REFRESH_TOKEN_SECURE = False

    alembic_config = Config("alembic.ini")
    command.upgrade(alembic_config, "head")
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


async def _seed_inviter(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    async with session_maker.begin() as session:
        await session.execute(
            text(
                "INSERT INTO identity_accounts "
                "(id, hashed_password, phone_number, role, status, created_at, updated_at) "
                "VALUES (:id, 'seed-hash', '+989000000001', 'USER', 'ACTIVE', :now, :now) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": INVITER_ID, "now": now},
        )
        await session.execute(
            text(
                "INSERT INTO identity_profiles "
                "(user_id, first_name, last_name, invitation_code, invited_by_user_id) "
                "VALUES (:id, 'Seed', 'Inviter', :code, NULL) "
                "ON CONFLICT (user_id) DO NOTHING"
            ),
            {"id": INVITER_ID, "code": INVITATION_CODE},
        )
        await session.execute(
            text(
                "INSERT INTO gamification_profiles "
                "(user_id, total_xp_half_units, level, streak_days, "
                "activated_invite_count, frozen_days, last_finalized_date, "
                "created_at, updated_at) "
                "VALUES (:id, 0, 1, 0, 0, 2, :day, :now, :now) "
                "ON CONFLICT (user_id) DO NOTHING"
            ),
            {"id": INVITER_ID, "day": now.date() - timedelta(days=1), "now": now},
        )


async def _seed_profile_resolve_users(
    session_maker: async_sessionmaker[AsyncSession],
) -> None:
    now = datetime.now(UTC)
    users: tuple[tuple[UUID, str, str, str, str, str], ...] = (
        (
            PROFILE_RESOLVE_FIRST_ID,
            "First",
            "User",
            "avatar-first",
            "ACTIVE",
            "PROFILERES001",
        ),
        (
            PROFILE_RESOLVE_SECOND_ID,
            "Second",
            "User",
            "avatar-second",
            "ACTIVE",
            "PROFILERES002",
        ),
        (
            PROFILE_RESOLVE_INACTIVE_ID,
            "Inactive",
            "User",
            "avatar-inactive",
            "PENDING_ACTIVATION",
            "PROFILERES003",
        ),
        (
            PROFILE_RESOLVE_NO_AVATAR_ID,
            "No",
            "Avatar",
            "",
            "ACTIVE",
            "PROFILERES004",
        ),
    )
    async with session_maker.begin() as session:
        for user_id, first_name, last_name, avatar, status, invitation_code in users:
            await session.execute(
                text(
                    "INSERT INTO identity_accounts "
                    "(id, hashed_password, phone_number, role, status, created_at, updated_at) "
                    "VALUES (:id, 'seed-hash', :phone, 'USER', :status, :now, :now)"
                ),
                {
                    "id": user_id,
                    "phone": f"+989{user_id.int % 10**9:09d}",
                    "status": status,
                    "now": now,
                },
            )
            await session.execute(
                text(
                    "INSERT INTO identity_profiles "
                    "(user_id, first_name, last_name, avatar, invitation_code, invited_by_user_id) "
                    "VALUES (:id, :first_name, :last_name, :avatar, :invitation_code, NULL)"
                ),
                {
                    "id": user_id,
                    "first_name": first_name,
                    "last_name": last_name,
                    "avatar": avatar or None,
                    "invitation_code": invitation_code,
                },
            )
        await session.execute(
            text(
                "INSERT INTO identity_accounts "
                "(id, hashed_password, phone_number, role, status, created_at, updated_at) "
                "VALUES (:id, 'seed-hash', :phone, 'USER', 'ACTIVE', :now, :now)"
            ),
            {
                "id": PROFILE_RESOLVE_INCOMPLETE_ID,
                "phone": "+989000000015",
                "now": now,
            },
        )


async def _seed_inactive_curriculum_student(
    session_maker: async_sessionmaker[AsyncSession], curriculum_id: UUID
) -> None:
    now = datetime.now(UTC)
    async with session_maker.begin() as session:
        await session.execute(
            text(
                "INSERT INTO identity_accounts "
                "(id, hashed_password, phone_number, role, status, created_at, updated_at) "
                "VALUES (:id, 'seed-hash', '+989000000016', 'USER', "
                "'PENDING_ACTIVATION', :now, :now) "
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"id": CURRICULUM_LOOKUP_INACTIVE_ID, "now": now},
        )
        await session.execute(
            text(
                "INSERT INTO identity_profiles "
                "(user_id, first_name, last_name, avatar, curriculum_id, "
                "invitation_code, invited_by_user_id) "
                "VALUES (:id, 'Inactive', 'Student', 'avatar-inactive', "
                ":curriculum_id, 'CURRICULUM01', NULL) "
                "ON CONFLICT (user_id) DO NOTHING"
            ),
            {
                "id": CURRICULUM_LOOKUP_INACTIVE_ID,
                "curriculum_id": curriculum_id,
            },
        )


def _inviter_token() -> str:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(
        TokenIdentity(
            user_id=identity_domain.UserId(INVITER_ID),
            role=identity_domain.PlatformRole.USER,
        )
    )


async def _client_and_consumer(
    session_maker: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[AsyncClient, EventConsumer]]:
    redis_client = Redis.from_url(  # # type: ignore
        ENVS.REDIS.get_url, decode_responses=False
    )  # # type: ignore
    app.dependency_overrides[get_identity_session_maker] = lambda: session_maker
    app.dependency_overrides[get_redis_client] = partial(_provide_redis, redis_client)

    load_handler_modules()

    consumer = EventConsumer(
        repo=PostgresEventRepo(),
        session_maker=session_maker,
        redis_client=redis_client,
        registry=DEFAULT_REGISTRY,
        batch_size=20,
        lease_seconds=30,
        retry_policy=RetryPolicy(
            max_attempts=3,
            base_delay_seconds=0.01,
            backoff_multiplier=2,
            max_delay_seconds=0.1,
            jitter_ratio=0,
        ),
    )

    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            yield client, consumer

    finally:
        app.dependency_overrides.clear()
        await redis_client.aclose()


@pytest.mark.e2e
def test_academic_migration_rejects_nonempty_legacy_strings(
    identity_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(identity_containers)
    alembic_config = Config("alembic.ini")
    command.downgrade(alembic_config, "d2f4b6e8a013")

    async def seed_legacy_academic_values() -> None:
        now = datetime.now(UTC)
        async with session_maker.begin() as session:
            await session.execute(
                text(
                    "INSERT INTO identity_accounts "
                    "(id, hashed_password, phone_number, role, status, created_at, "
                    "updated_at, activated_at) VALUES "
                    "(:id, 'legacy-hash', '+989000000002', 'USER', 'ACTIVE', "
                    ":now, :now, :now)"
                ),
                {
                    "id": UUID("0198d36d-11d0-7000-8000-000000000002"),
                    "now": now,
                },
            )
            await session.execute(
                text(
                    "INSERT INTO identity_profiles "
                    "(user_id, first_name, last_name, invitation_code, "
                    "education_level, grade_level) VALUES "
                    "(:id, 'Legacy', 'Student', 'LEGACY000001', "
                    "'متوسطه دوم', 'یازدهم')"
                ),
                {"id": UUID("0198d36d-11d0-7000-8000-000000000002")},
            )

    asyncio.run(seed_legacy_academic_values())
    with pytest.raises(RuntimeError, match="legacy education fields to be empty"):
        command.upgrade(alembic_config, "head")


@pytest.mark.e2e
def test_registration_activation_and_authentication_end_to_end(
    identity_containers: ContainerEndpoints,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session_maker = _configure(identity_containers)

    async def scenario() -> None:
        await _seed_inviter(session_maker)
        async for client, consumer in _client_and_consumer(session_maker):
            invalid_invitation = await client.post(
                _url("/auth/register"),
                json={
                    "first_name": "Invalid",
                    "last_name": "Invitation",
                    "phone_number": "09121111111",
                    "password": "password",
                    "role": "user",
                    "referral_code": "ZZZZZZZZZZZZ",
                },
            )
            assert invalid_invitation.status_code == 400

            registration = await client.post(
                _url("/auth/register"),
                json={
                    "first_name": "Ali",
                    "last_name": "Ahmadi",
                    "phone_number": "09121234567",
                    "password": "password",
                    "role": "counselor",
                    "referral_code": INVITATION_CODE.lower(),
                },
            )

            assert registration.status_code == 201

            registered_user_id = registration.json()["data"]["user_id"]

            assert registered_user_id
            assert client.cookies.get("otp_challenge")

            async with session_maker() as session:
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM identity_accounts "
                            "WHERE phone_number = '+989121234567'"
                        )
                    )
                    == 1
                )
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM outbox_events "
                            "WHERE event_type LIKE :event_type "
                            "AND payload->'data'->>'user_id' = :user_id"
                        ),
                        {
                            "event_type": "%:UserRegistered",
                            "user_id": registered_user_id,
                        },
                    )
                    == 1
                )

            duplicate = await client.post(
                _url("/auth/register"),
                json={
                    "first_name": "Ali",
                    "last_name": "Ahmadi",
                    "phone_number": "+989121234567",
                    "password": "password",
                    "role": "counselor",
                    "referral_code": INVITATION_CODE,
                },
            )
            assert duplicate.status_code == 409

            pending_login = await client.post(
                _url("/auth/login"),
                json={"phone_number": "09121234567", "password": "password"},
            )
            assert pending_login.status_code == 403

            wrong_password = await client.post(
                _url("/auth/login"),
                json={"phone_number": "09121234567", "password": "wrong"},
            )
            assert wrong_password.status_code == 401

            consumed = await consumer.run_once()
            assert consumed.completed_deliveries == 1

            output = capsys.readouterr().out
            match = OTP_PATTERN.search(output)
            assert match is not None

            redelivery = await consumer.run_once()
            assert redelivery.completed_deliveries == 0
            assert capsys.readouterr().out == ""

            activation = await client.post(
                _url("/auth/otp/verify"),
                json={"code": match.group(1)},
            )
            assert activation.status_code == 200

            login = await client.post(
                _url("/auth/login"),
                json={"phone_number": "989121234567", "password": "password"},
            )
            assert login.status_code == 200

            inviter_summary = await client.get(
                _url("/users/me/invitation"),
                headers={"Authorization": f"Bearer {_inviter_token()}"},
            )
            assert inviter_summary.status_code == 200
            assert inviter_summary.json()["data"] == {
                "invitation_code": INVITATION_CODE,
                "activated_invite_count": 1,
            }

            access_token = login.json()["data"]["access_token"]
            assert client.cookies.get("refresh_token")

            refreshed = await client.post(_url("/auth/refresh"))
            assert refreshed.status_code == 200
            assert refreshed.json()["data"]["access_token"]

            logout = await client.post(
                _url("/auth/logout"),
                headers={"Authorization": f"Bearer {access_token}"},
            )
            assert logout.status_code == 200

            with pytest.raises(DBAPIError):
                async with session_maker.begin() as session:
                    await session.execute(
                        text("UPDATE identity_accounts SET role = 'invalid'")
                    )

    asyncio.run(scenario())


@pytest.mark.e2e
def test_redis_unavailability_returns_service_unavailable(
    identity_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(identity_containers)

    async def scenario() -> None:
        await _seed_inviter(session_maker)
        async for client, _consumer in _client_and_consumer(session_maker):
            registration = await client.post(
                _url("/auth/register"),
                json={
                    "first_name": "Reza",
                    "last_name": "Moradi",
                    "phone_number": "09901234567",
                    "password": "password",
                    "role": "user",
                },
            )
            assert registration.status_code == 201

            real_port = ENVS.REDIS.PORT
            ENVS.REDIS.PORT = 1
            unavailable_redis = Redis.from_url(  # # type: ignore
                ENVS.REDIS.get_url, decode_responses=False
            )
            app.dependency_overrides[get_redis_client] = partial(
                _provide_redis, unavailable_redis
            )

            try:
                response = await client.post(
                    _url("/auth/otp/verify"), json={"code": "000000"}
                )
            finally:
                ENVS.REDIS.PORT = real_port
                await unavailable_redis.aclose()

            assert response.status_code == 503

    asyncio.run(scenario())


@pytest.mark.e2e
def test_public_batch_identity_profile_resolution(
    identity_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(identity_containers)

    async def scenario() -> None:
        await _seed_profile_resolve_users(session_maker)
        async for client, _consumer in _client_and_consumer(session_maker):
            resolved = await client.post(
                _url("/users/profiles/resolve"),
                json={
                    "user_ids": [
                        str(PROFILE_RESOLVE_SECOND_ID),
                        str(PROFILE_RESOLVE_FIRST_ID),
                        str(PROFILE_RESOLVE_SECOND_ID),
                    ]
                },
            )
            assert resolved.status_code == 200
            assert resolved.json()["data"]["items"] == [
                {
                    "user_id": str(PROFILE_RESOLVE_SECOND_ID),
                    "avatar": "avatar-second",
                    "full_name": "Second User",
                },
                {
                    "user_id": str(PROFILE_RESOLVE_FIRST_ID),
                    "avatar": "avatar-first",
                    "full_name": "First User",
                },
            ]

            unresolved = await client.post(
                _url("/users/profiles/resolve"),
                json={
                    "user_ids": [
                        str(PROFILE_RESOLVE_FIRST_ID),
                        str(PROFILE_RESOLVE_INACTIVE_ID),
                        str(PROFILE_RESOLVE_INCOMPLETE_ID),
                    ]
                },
            )
            assert unresolved.status_code == 404
            assert unresolved.json()["data"] is None

            no_avatar = await client.post(
                _url("/users/profiles/resolve"),
                json={"user_ids": [str(PROFILE_RESOLVE_NO_AVATAR_ID)]},
            )
            assert no_avatar.status_code == 404

            invalid = await client.post(
                _url("/users/profiles/resolve"),
                json={"user_ids": ["not-a-uuid"]},
            )
            assert invalid.status_code == 422

            empty = await client.post(
                _url("/users/profiles/resolve"), json={"user_ids": []}
            )
            assert empty.status_code == 422

            oversized = await client.post(
                _url("/users/profiles/resolve"),
                json={"user_ids": [str(PROFILE_RESOLVE_FIRST_ID)] * 101},
            )
            assert oversized.status_code == 422

    asyncio.run(scenario())


@pytest.mark.e2e
def test_otp_attempt_and_resend_limits_end_to_end(
    identity_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(identity_containers)

    async def scenario() -> None:
        await _seed_inviter(session_maker)
        async for client, consumer in _client_and_consumer(session_maker):
            registration = await client.post(
                _url("/auth/register"),
                json={
                    "first_name": "Sara",
                    "last_name": "Karimi",
                    "phone_number": "09351234567",
                    "password": "password",
                    "role": "user",
                    "referral_code": INVITATION_CODE,
                },
            )

            assert registration.status_code == 201
            await consumer.run_once()

            for _ in range(ENVS.OTP.MAX_VERIFY_ATTEMPTS - 1):
                invalid = await client.post(
                    _url("/auth/otp/verify"), json={"code": "000000"}
                )
                assert invalid.status_code == 400

            exhausted = await client.post(
                _url("/auth/otp/verify"), json={"code": "000000"}
            )
            assert exhausted.status_code == 429

            resend = await client.post(
                _url("/auth/otp/resend"), json={"phone_number": "09351234567"}
            )
            assert resend.status_code == 202

            limited = await client.post(
                _url("/auth/otp/resend"), json={"phone_number": "09351234567"}
            )
            assert limited.status_code == 429

            redis = Redis.from_url(ENVS.REDIS.get_url)  # # type: ignore
            try:
                challenge = client.cookies.get("otp_challenge")
                assert challenge is not None

                # The resend challenge is not present until its Outbox delivery runs.
                assert await redis.exists(f"identity:otp:challenge:{challenge}") == 0

                await consumer.run_once()
                ttl = await redis.ttl(f"identity:otp:challenge:{challenge}")
                assert 0 < ttl <= ENVS.OTP.TTL_SECONDS

            finally:
                await redis.aclose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_stepper_registration_and_curriculum_update_end_to_end(
    identity_containers: ContainerEndpoints,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session_maker = _configure(identity_containers)

    async def scenario() -> None:
        bootstrap = LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
            outbox_writer=OutboxWriter(PostgresEventRepo()),
        )
        await bootstrap.seed_required_data()
        await bootstrap.reconcile(
            catalog_manifest=DIRECTORY_MANIFESTS.catalog,
            instructor_manifest=DIRECTORY_MANIFESTS.instructors,
            resource_manifest=DIRECTORY_MANIFESTS.resources,
            academic_manifest=DIRECTORY_MANIFESTS.academic,
        )
        grade_eleven = next(
            grade
            for grade in DIRECTORY_MANIFESTS.academic.grades
            if grade.ordinal == 11
        )
        curricula = tuple(
            item
            for item in DIRECTORY_MANIFESTS.academic.curricula
            if item.grade_id == grade_eleven.grade_id
        )

        async for client, consumer in _client_and_consumer(session_maker):
            started = await client.post(
                _url("/v1/auth/registration/start"),
                json={"phone_number": "09121234567", "password": "password"},
            )
            assert started.status_code == 202
            await consumer.run_once()
            match = OTP_PATTERN.search(capsys.readouterr().out)
            assert match is not None

            verified = await client.post(
                _url("/v1/auth/registration/otp/verify"),
                json={"code": match.group(1)},
            )
            assert verified.status_code == 200

            unavailable = await client.put(
                _url("/v1/auth/registration/profile"),
                json={
                    "avatar": "avatar-1",
                    "first_name": "Ali",
                    "last_name": "Ahmadi",
                    "role": "student",
                    "curriculum_id": str(UUID(int=1)),
                },
            )
            assert unavailable.status_code == 400

            completed = await client.put(
                _url("/v1/auth/registration/profile"),
                json={
                    "avatar": "avatar-1",
                    "first_name": "Ali",
                    "last_name": "Ahmadi",
                    "role": "student",
                    "curriculum_id": str(curricula[0].curriculum_id),
                },
            )
            assert completed.status_code == 200
            access_token = completed.json()["data"]["access_token"]
            headers: dict[str, str] = {"Authorization": f"Bearer {access_token}"}

            current = await client.get(
                _url("/v1/users/me/curriculum"), headers=headers
            )
            assert current.status_code == 200
            assert current.json()["data"]["curriculum_id"] == str(
                curricula[0].curriculum_id
            )

            updated = await client.put(
                _url("/v1/users/me/curriculum"),
                headers=headers,
                json={"curriculum_id": str(curricula[1].curriculum_id)},
            )
            assert updated.status_code == 200
            assert updated.json()["data"]["curriculum_id"] == str(
                curricula[1].curriculum_id
            )

            retired_manifest = replace(
                DIRECTORY_MANIFESTS.academic,
                curricula=tuple(
                    item
                    for item in DIRECTORY_MANIFESTS.academic.curricula
                    if item.curriculum_id != curricula[2].curriculum_id
                ),
            )
            await bootstrap.reconcile(
                catalog_manifest=DIRECTORY_MANIFESTS.catalog,
                instructor_manifest=DIRECTORY_MANIFESTS.instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=retired_manifest,
            )
            retired_update = await client.put(
                _url("/v1/users/me/curriculum"),
                headers=headers,
                json={"curriculum_id": str(curricula[2].curriculum_id)},
            )
            assert retired_update.status_code == 400
            async with session_maker() as session:
                persisted_curriculum_id = await session.scalar(
                    text(
                        "SELECT curriculum_id FROM identity_profiles "
                        "WHERE user_id = :user_id"
                    ),
                    {"user_id": UUID(completed.json()["data"]["user_id"])},
                )
            assert persisted_curriculum_id == curricula[1].curriculum_id

            counselor_started = await client.post(
                _url("/v1/auth/registration/start"),
                json={"phone_number": "09121111111", "password": "password"},
            )
            assert counselor_started.status_code == 202
            await consumer.run_once()
            counselor_match = OTP_PATTERN.search(capsys.readouterr().out)
            assert counselor_match is not None
            counselor_verified = await client.post(
                _url("/v1/auth/registration/otp/verify"),
                json={"code": counselor_match.group(1)},
            )
            assert counselor_verified.status_code == 200
            counselor_with_curriculum = await client.put(
                _url("/v1/auth/registration/profile"),
                json={
                    "avatar": "avatar-2",
                    "first_name": "Sara",
                    "last_name": "Counselor",
                    "role": "counselor",
                    "curriculum_id": str(curricula[0].curriculum_id),
                },
            )
            assert counselor_with_curriculum.status_code == 400
            counselor_completed = await client.put(
                _url("/v1/auth/registration/profile"),
                json={
                    "avatar": "avatar-2",
                    "first_name": "Sara",
                    "last_name": "Counselor",
                    "role": "counselor",
                },
            )
            assert counselor_completed.status_code == 200
            counselor_headers: dict[str, str] = {
                "Authorization": (
                    f"Bearer {counselor_completed.json()['data']['access_token']}"
                )
            }
            assert (
                await client.get(
                    _url("/v1/users/me/curriculum"), headers=counselor_headers
                )
            ).status_code == 403
            assert (
                await client.put(
                    _url("/v1/users/me/curriculum"),
                    headers=counselor_headers,
                    json={"curriculum_id": str(curricula[0].curriculum_id)},
                )
            ).status_code == 403

            student_id = completed.json()["data"]["user_id"]
            curriculum_path = f"/v1/users/{student_id}/curriculum"
            counselor_lookup = await client.get(
                _url(curriculum_path), headers=counselor_headers
            )
            assert counselor_lookup.status_code == 200
            assert counselor_lookup.json()["data"]["curriculum_id"] == str(
                curricula[1].curriculum_id
            )

            forbidden_student_lookup = await client.get(
                _url(curriculum_path), headers=headers
            )
            assert forbidden_student_lookup.status_code == 403

            unauthenticated_lookup = await client.get(_url(curriculum_path))
            assert unauthenticated_lookup.status_code == 401

            admin_token = JWT(
                secret_key=ENVS.JWT.SECRET_KEY,
                algorithm=ENVS.JWT.ALGORITHM,
                access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
                refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
            ).create_access(
                TokenIdentity(
                    user_id=identity_domain.UserId(CURRICULUM_LOOKUP_ADMIN_ID),
                    role=identity_domain.PlatformRole.ADMIN,
                )
            )
            admin_headers: dict[str, str] = {
                "Authorization": f"Bearer {admin_token}"
            }
            admin_lookup = await client.get(
                _url(curriculum_path), headers=admin_headers
            )
            assert admin_lookup.status_code == 200
            assert admin_lookup.json()["data"]["curriculum_id"] == str(
                curricula[1].curriculum_id
            )

            await _seed_inactive_curriculum_student(
                session_maker, curricula[0].curriculum_id
            )
            inactive_lookup = await client.get(
                _url(
                    f"/v1/users/{CURRICULUM_LOOKUP_INACTIVE_ID}/curriculum"
                ),
                headers=counselor_headers,
            )
            assert inactive_lookup.status_code == 404

            nonstudent_id = counselor_completed.json()["data"]["user_id"]
            nonstudent_lookup = await client.get(
                _url(f"/v1/users/{nonstudent_id}/curriculum"),
                headers=counselor_headers,
            )
            assert nonstudent_lookup.status_code == 404

            missing_lookup = await client.get(
                _url(f"/v1/users/{CURRICULUM_LOOKUP_MISSING_ID}/curriculum"),
                headers=counselor_headers,
            )
            assert missing_lookup.status_code == 404

            malformed_lookup = await client.get(
                _url("/v1/users/not-a-uuid/curriculum"),
                headers=counselor_headers,
            )
            assert malformed_lookup.status_code == 422

    asyncio.run(scenario())
