import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any, cast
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
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy, event_type_for
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.events.infrastructure.db_models import OutboxEvent
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_identity_session_maker,
)
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.study import domain as study_domain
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
    ENVS.JWT.SECRET_KEY = "notifications-e2e-secret-at-least-32-bytes"

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _headers(user_id: UUID) -> dict[str, str]:
    token = JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(
        TokenIdentity(
            user_id=identity_domain.UserId(user_id),
            role=identity_domain.PlatformRole.USER,
        )
    )
    return {"Authorization": f"Bearer {token}"}


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    phone_number: str,
    activated_at: datetime,
) -> None:
    async with session_maker.begin() as session:
        await session.execute(
            sa.insert(AccountModel).values(
                {
                    AccountModel.id: identity_domain.UserId(user_id),
                    AccountModel.hashed_password: "unused-password-hash",
                    AccountModel.phone_number: phone_number,
                    AccountModel.role: identity_domain.PlatformRole.USER,
                    AccountModel.status: identity_domain.AccountStatus.ACTIVE,
                    AccountModel.created_at: activated_at,
                    AccountModel.updated_at: activated_at,
                    AccountModel.activated_at: activated_at,
                }
            )
        )
        await session.execute(
            sa.insert(ProfileModel).values(
                {
                    ProfileModel.user_id: identity_domain.UserId(user_id),
                    ProfileModel.first_name: "Test",
                    ProfileModel.last_name: "Recipient",
                    ProfileModel.invitation_code: str(user_id)
                    .replace("-", "")[:12]
                    .upper(),
                    ProfileModel.invited_by_user_id: None,
                }
            )
        )


@pytest.mark.e2e
def test_room_join_request_notifies_only_owner_through_outbox(
    notifications_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(notifications_containers)

    async def scenario() -> None:
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_identity_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client
        activated_at = datetime.now(UTC) - timedelta(days=1)
        owner_id = uuid4()
        admin_id = uuid4()
        requester_id = uuid4()
        second_requester_id = uuid4()
        outsider_id = uuid4()
        users: tuple[tuple[UUID, str], ...] = (
            (owner_id, "+989120000011"),
            (admin_id, "+989120000012"),
            (requester_id, "+989120000013"),
            (second_requester_id, "+989120000014"),
            (outsider_id, "+989120000015"),
        )
        for user_id, phone_number in users:
            await _seed_user(
                session_maker,
                user_id=user_id,
                phone_number=phone_number,
                activated_at=activated_at,
            )

        owner_headers: dict[str, str] = _headers(owner_id)
        admin_headers: dict[str, str] = _headers(admin_id)
        requester_headers: dict[str, str] = _headers(requester_id)
        second_requester_headers: dict[str, str] = _headers(second_requester_id)
        outsider_headers: dict[str, str] = _headers(outsider_id)
        load_handler_modules()
        consumer = EventConsumer(
            repo=PostgresEventRepo(),
            session_maker=session_maker,
            redis_client=redis_client,
            registry=DEFAULT_REGISTRY,
            batch_size=100,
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
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                created = await client.post(
                    "/v1/study/rooms",
                    headers=owner_headers,
                    json={
                        "name": "Owner notification room",
                        "image": "room-image",
                        "description": None,
                        "visibility": "visible",
                        "join_policy": "approval_required",
                        "capacity": 10,
                    },
                )
                assert created.status_code == 201, created.text
                room_id = created.json()["data"]["room_id"]

                requested = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=requester_headers,
                )
                assert requested.status_code == 201, requested.text
                request_id = requested.json()["data"]["request_id"]

                result = await consumer.run_once()
                assert result.dead_lettered_events == 0
                assert result.dead_lettered_deliveries == 0

                owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                assert owner_page.status_code == 200, owner_page.text
                items = cast(list[dict[str, Any]], owner_page.json()["data"]["items"])
                assert len(items) == 1
                notification: dict[str, Any] = items[0]
                assert notification["kind"] == "study_room_join_requested"
                assert notification["origin"] == "automated"
                assert notification["metadata"] == {
                    "room_id": room_id,
                    "request_id": request_id,
                    "requester_id": str(requester_id),
                }
                assert "title" not in notification
                assert "body" not in notification

                for headers in (requester_headers, outsider_headers):
                    page = await client.get("/v1/notifications", headers=headers)
                    assert page.status_code == 200
                    assert page.json()["data"]["items"] == []

                notification_id = notification["notification_id"]
                marked = await client.post(
                    f"/v1/notifications/{notification_id}/read",
                    headers=owner_headers,
                )
                assert marked.status_code == 200
                assert marked.json()["data"]["is_read"] is True
                assert "title" not in marked.json()["data"]
                assert "body" not in marked.json()["data"]

                async with session_maker() as session:
                    event_id = await session.scalar(
                        sa.select(OutboxEvent.id)
                        .where(
                            OutboxEvent.event_type
                            == event_type_for(study_domain.StudyRoomJoinRequested)
                        )
                        .order_by(OutboxEvent.id.desc())
                        .limit(1)
                    )
                assert event_id is not None
                assert await consumer.replay_deliveries(event_id=event_id) == 1
                replayed = await consumer.run_once()
                assert replayed.completed_deliveries == 1

                replay_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                assert len(replay_page.json()["data"]["items"]) == 1

                admin_joined = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=admin_headers,
                )
                assert admin_joined.status_code == 201
                admin_request_id = admin_joined.json()["data"]["request_id"]
                admin_accepted = await client.patch(
                    f"/v1/study/rooms/{room_id}/join-requests/{admin_request_id}",
                    headers=owner_headers,
                    json={"decision": "accepted"},
                )
                assert admin_accepted.status_code == 200
                admin_assigned = await client.patch(
                    f"/v1/study/rooms/{room_id}/memberships/{admin_id}",
                    headers=owner_headers,
                    json={"role": "admin"},
                )
                assert admin_assigned.status_code == 200

                owner_rejected = await client.patch(
                    f"/v1/study/rooms/{room_id}/join-requests/{request_id}",
                    headers=owner_headers,
                    json={"decision": "rejected"},
                )
                assert owner_rejected.status_code == 200

                second_requested = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=second_requester_headers,
                )
                assert second_requested.status_code == 201
                second_request_id = second_requested.json()["data"]["request_id"]
                admin_rejected = await client.patch(
                    f"/v1/study/rooms/{room_id}/join-requests/{second_request_id}",
                    headers=admin_headers,
                    json={"decision": "rejected"},
                )
                assert admin_rejected.status_code == 200

                rejected_result = await consumer.run_once()
                assert rejected_result.dead_lettered_events == 0
                assert rejected_result.dead_lettered_deliveries == 0

                first_requester_page = await client.get(
                    "/v1/notifications", headers=requester_headers
                )
                first_requester_items = cast(
                    list[dict[str, Any]],
                    first_requester_page.json()["data"]["items"],
                )
                assert [
                    item
                    for item in first_requester_items
                    if item["kind"] == "study_room_join_request_rejected"
                    and item["metadata"]["request_id"] == request_id
                ]

                second_requester_page = await client.get(
                    "/v1/notifications", headers=second_requester_headers
                )
                second_requester_items = cast(
                    list[dict[str, Any]],
                    second_requester_page.json()["data"]["items"],
                )
                assert [
                    item
                    for item in second_requester_items
                    if item["kind"] == "study_room_join_request_rejected"
                    and item["metadata"]
                    == {"room_id": room_id, "request_id": second_request_id}
                ]

                owner_rejection_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                owner_rejection_items = cast(
                    list[dict[str, Any]],
                    owner_rejection_page.json()["data"]["items"],
                )
                owner_rejections = [
                    item
                    for item in owner_rejection_items
                    if item["kind"]
                    == "study_room_join_request_rejected_by_admin"
                ]
                assert len(owner_rejections) == 1
                assert owner_rejections[0]["metadata"] == {
                    "room_id": room_id,
                    "request_id": second_request_id,
                    "requester_id": str(second_requester_id),
                    "rejected_by": str(admin_id),
                }
                assert all(
                    item["metadata"].get("request_id") != request_id
                    for item in owner_rejections
                )

                for headers in (admin_headers, outsider_headers):
                    page = await client.get("/v1/notifications", headers=headers)
                    assert page.status_code == 200
                    assert page.json()["data"]["items"] == []

                async with session_maker() as session:
                    rejection_event_id = await session.scalar(
                        sa.select(OutboxEvent.id)
                        .where(
                            OutboxEvent.event_type
                            == event_type_for(
                                study_domain.StudyRoomJoinRequestRejected
                            )
                        )
                        .order_by(OutboxEvent.id.desc())
                        .limit(1)
                    )
                assert rejection_event_id is not None
                assert (
                    await consumer.replay_deliveries(event_id=rejection_event_id) == 1
                )
                rejection_replay = await consumer.run_once()
                assert rejection_replay.completed_deliveries == 1

                replayed_owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                replayed_owner_items = cast(
                    list[dict[str, Any]],
                    replayed_owner_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"]
                        == "study_room_join_request_rejected_by_admin"
                        for item in replayed_owner_items
                    )
                    == 1
                )
                replayed_requester_page = await client.get(
                    "/v1/notifications", headers=second_requester_headers
                )
                replayed_requester_items = cast(
                    list[dict[str, Any]],
                    replayed_requester_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"] == "study_room_join_request_rejected"
                        for item in replayed_requester_items
                    )
                    == 1
                )

                legacy_event = study_domain.StudyRoomJoinRequestRejected(
                    room_id=study_domain.RoomId(UUID(room_id)),
                    request_id=study_domain.JoinRequestId(uuid4()),
                    user_id=study_domain.UserId(requester_id),
                    rejected_by=study_domain.UserId(admin_id),
                    owner_id=None,
                )
                async with session_maker.begin() as session:
                    await OutboxWriter(PostgresEventRepo()).write(
                        session=session,
                        events=(legacy_event,),
                        schema_version=1,
                    )
                legacy_result = await consumer.run_once()
                assert legacy_result.dead_lettered_events == 0
                legacy_requester_page = await client.get(
                    "/v1/notifications", headers=requester_headers
                )
                legacy_requester_items = cast(
                    list[dict[str, Any]],
                    legacy_requester_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"] == "study_room_join_request_rejected"
                        for item in legacy_requester_items
                    )
                    == 2
                )
                legacy_owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                legacy_owner_items = cast(
                    list[dict[str, Any]],
                    legacy_owner_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"]
                        == "study_room_join_request_rejected_by_admin"
                        for item in legacy_owner_items
                    )
                    == 1
                )

                properties = cast(
                    dict[str, Any],
                    app.openapi()["components"]["schemas"]["NotificationOut"][
                        "properties"
                    ],
                )
                assert "title" not in properties
                assert "body" not in properties
                kind_values = cast(
                    list[str],
                    app.openapi()["components"]["schemas"]["NotificationKind"][
                        "enum"
                    ],
                )
                assert {
                    "study_room_join_request_rejected",
                    "study_room_join_request_rejected_by_admin",
                } <= set(kind_values)
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
