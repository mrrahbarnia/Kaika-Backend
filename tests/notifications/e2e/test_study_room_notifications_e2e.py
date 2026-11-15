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
from src.modules.counselor_relations import domain as counselor_domain
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy, event_type_for
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.events.infrastructure.db_models import (
    EventHandlerDelivery,
    OutboxEvent,
)
from src.modules.events.types import EventHandlerDeliveryStatus, EventId
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_identity_session_maker,
)
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.notifications.infra.db_models import (
    NotificationMessageModel,
    NotificationReadReceiptModel,
)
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


async def _requeue_completed_delivery(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    event_id: EventId,
    handler_name: str | None = None,
) -> None:
    now = datetime.now(UTC)
    statement = sa.update(EventHandlerDelivery).where(
        EventHandlerDelivery.event_id == event_id,
        EventHandlerDelivery.status == EventHandlerDeliveryStatus.COMPLETED,
    )
    if handler_name is not None:
        statement = statement.where(EventHandlerDelivery.handler_name == handler_name)
    async with session_maker.begin() as session:
        delivery_id = await session.scalar(
            statement.values(
                {
                    EventHandlerDelivery.status: EventHandlerDeliveryStatus.RETRY,
                    EventHandlerDelivery.attempt_count: 0,
                    EventHandlerDelivery.next_attempt_at: now,
                    EventHandlerDelivery.completed_at: None,
                    EventHandlerDelivery.last_error: None,
                    EventHandlerDelivery.last_error_at: None,
                    EventHandlerDelivery.updated_at: now,
                }
            )
            .returning(EventHandlerDelivery.id)
        )
    assert delivery_id is not None


@pytest.mark.e2e
def test_study_room_join_notifications_route_through_outbox(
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
        admin_accepted_user_id = uuid4()
        direct_joiner_id = uuid4()
        leaving_member_id = uuid4()
        admin_removed_member_id = uuid4()
        owner_removed_member_id = uuid4()
        outsider_id = uuid4()
        users: tuple[tuple[UUID, str], ...] = (
            (owner_id, "+989120000011"),
            (admin_id, "+989120000012"),
            (requester_id, "+989120000013"),
            (second_requester_id, "+989120000014"),
            (admin_accepted_user_id, "+989120000015"),
            (direct_joiner_id, "+989120000016"),
            (leaving_member_id, "+989120000017"),
            (admin_removed_member_id, "+989120000018"),
            (owner_removed_member_id, "+989120000019"),
            (outsider_id, "+989120000020"),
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
        admin_accepted_user_headers: dict[str, str] = _headers(
            admin_accepted_user_id
        )
        direct_joiner_headers: dict[str, str] = _headers(direct_joiner_id)
        leaving_member_headers: dict[str, str] = _headers(leaving_member_id)
        admin_removed_member_headers: dict[str, str] = _headers(
            admin_removed_member_id
        )
        owner_removed_member_headers: dict[str, str] = _headers(owner_removed_member_id)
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
                assert notification["action_status"] == "pending"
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
                async with session_maker() as session:
                    action_projection = (
                        await session.execute(
                            sa.select(
                                NotificationMessageModel.action_status,
                                NotificationMessageModel.action_entity_id,
                            ).where(
                                NotificationMessageModel.id == UUID(notification_id)
                            )
                        )
                    ).tuples().one()
                assert action_projection == ("pending", UUID(request_id))
                marked = await client.post(
                    f"/v1/notifications/{notification_id}/read",
                    headers=owner_headers,
                )
                assert marked.status_code == 200
                assert marked.json()["data"]["is_read"] is True
                assert marked.json()["data"]["action_status"] == "pending"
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
                await _requeue_completed_delivery(session_maker, event_id=event_id)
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

                admin_accepted_join = await client.post(
                    f"/v1/study/rooms/{room_id}/join",
                    headers=admin_accepted_user_headers,
                )
                assert admin_accepted_join.status_code == 201
                admin_accepted_request_id = admin_accepted_join.json()["data"][
                    "request_id"
                ]
                accepted_by_admin = await client.patch(
                    f"/v1/study/rooms/{room_id}/join-requests/"
                    f"{admin_accepted_request_id}",
                    headers=admin_headers,
                    json={"decision": "accepted"},
                )
                assert accepted_by_admin.status_code == 200

                open_room = await client.post(
                    "/v1/study/rooms",
                    headers=owner_headers,
                    json={
                        "name": "Direct join notification room",
                        "image": "open-room-image",
                        "description": None,
                        "visibility": "visible",
                        "join_policy": "open",
                        "capacity": 10,
                    },
                )
                assert open_room.status_code == 201, open_room.text
                open_room_id = open_room.json()["data"]["room_id"]
                directly_joined = await client.post(
                    f"/v1/study/rooms/{open_room_id}/join",
                    headers=direct_joiner_headers,
                )
                assert directly_joined.status_code == 201, directly_joined.text

                for member_headers in (
                    leaving_member_headers,
                    admin_removed_member_headers,
                    owner_removed_member_headers,
                ):
                    member_joined = await client.post(
                        f"/v1/study/rooms/{room_id}/join",
                        headers=member_headers,
                    )
                    assert member_joined.status_code == 201
                    member_request_id = member_joined.json()["data"]["request_id"]
                    member_accepted = await client.patch(
                        f"/v1/study/rooms/{room_id}/join-requests/"
                        f"{member_request_id}",
                        headers=owner_headers,
                        json={"decision": "accepted"},
                    )
                    assert member_accepted.status_code == 200

                member_left = await client.delete(
                    f"/v1/study/rooms/{room_id}/memberships/me",
                    headers=leaving_member_headers,
                )
                assert member_left.status_code == 200
                admin_removed = await client.delete(
                    f"/v1/study/rooms/{room_id}/memberships/{admin_removed_member_id}",
                    headers=admin_headers,
                )
                assert admin_removed.status_code == 200
                owner_removed = await client.delete(
                    f"/v1/study/rooms/{room_id}/memberships/{owner_removed_member_id}",
                    headers=owner_headers,
                )
                assert owner_removed.status_code == 200

                self_departure_room = await client.post(
                    "/v1/study/rooms",
                    headers=owner_headers,
                    json={
                        "name": "Owner departure room",
                        "image": "owner-departure-image",
                        "description": None,
                        "visibility": "visible",
                        "join_policy": "open",
                        "capacity": 10,
                    },
                )
                assert self_departure_room.status_code == 201
                self_departure_room_id = self_departure_room.json()["data"][
                    "room_id"
                ]
                owner_left = await client.delete(
                    f"/v1/study/rooms/{self_departure_room_id}/memberships/me",
                    headers=owner_headers,
                )
                assert owner_left.status_code == 200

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
                await consumer.run_once()
                second_request_id = second_requested.json()["data"]["request_id"]
                admin_rejected = await client.patch(
                    f"/v1/study/rooms/{room_id}/join-requests/{second_request_id}",
                    headers=admin_headers,
                    json={"decision": "rejected"},
                )
                assert admin_rejected.status_code == 200

                while True:
                    rejected_result = await consumer.run_once()
                    if rejected_result.completed_deliveries > 0:
                        continue
                    if rejected_result.retried_deliveries > 0:
                        await asyncio.sleep(0.05)
                        continue
                    break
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
                owner_action_items = {
                    item["metadata"]["request_id"]: item
                    for item in owner_rejection_items
                    if item["kind"] == "study_room_join_requested"
                }
                assert owner_action_items[request_id]["action_status"] == "rejected"
                assert owner_action_items[request_id]["is_read"] is True
                assert (
                    owner_action_items[admin_accepted_request_id]["action_status"]
                    == "accepted"
                )
                assert owner_action_items[admin_accepted_request_id]["is_read"] is True
                assert (
                    owner_action_items[second_request_id]["action_status"]
                    == "rejected"
                )
                assert owner_action_items[second_request_id]["is_read"] is True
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

                owner_joined_notifications = [
                    item
                    for item in owner_rejection_items
                    if item["kind"] == "study_room_user_joined"
                ]
                assert len(owner_joined_notifications) == 2
                assert {
                    (
                        item["metadata"]["room_id"],
                        item["metadata"]["user_id"],
                        item["metadata"].get("accepted_by"),
                    )
                    for item in owner_joined_notifications
                } == {
                    (room_id, str(admin_accepted_user_id), str(admin_id)),
                    (open_room_id, str(direct_joiner_id), None),
                }
                assert all(
                    item["metadata"]["user_id"] != str(admin_id)
                    for item in owner_joined_notifications
                )

                owner_left_notifications = [
                    item
                    for item in owner_rejection_items
                    if item["kind"] == "study_room_user_left"
                ]
                assert len(owner_left_notifications) == 1
                assert owner_left_notifications[0]["metadata"] == {
                    "room_id": room_id,
                    "user_id": str(leaving_member_id),
                }
                assert owner_left_notifications[0]["action_status"] is None
                assert owner_left_notifications[0].get("action_entity_id") is None

                owner_removed_notifications = [
                    item
                    for item in owner_rejection_items
                    if item["kind"] == "study_room_user_removed_by_admin"
                ]
                assert len(owner_removed_notifications) == 1
                assert owner_removed_notifications[0]["metadata"] == {
                    "room_id": room_id,
                    "user_id": str(admin_removed_member_id),
                    "removed_by": str(admin_id),
                }

                for headers in (
                    admin_headers,
                    admin_accepted_user_headers,
                    direct_joiner_headers,
                    leaving_member_headers,
                    admin_removed_member_headers,
                    owner_removed_member_headers,
                    outsider_headers,
                ):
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
                await _requeue_completed_delivery(
                    session_maker,
                    event_id=rejection_event_id,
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

                async with session_maker() as session:
                    joined_event_id = await session.scalar(
                        sa.select(OutboxEvent.id)
                        .where(
                            OutboxEvent.event_type
                            == event_type_for(study_domain.UserJoinedStudyRoom)
                        )
                        .order_by(OutboxEvent.id.desc())
                        .limit(1)
                    )
                assert joined_event_id is not None
                await _requeue_completed_delivery(
                    session_maker,
                    event_id=joined_event_id,
                    handler_name=(
                        "src.modules.notifications.application.event_handlers:"
                        "notify_study_room_user_joined"
                    ),
                )
                joined_replay = await consumer.run_once()
                assert joined_replay.completed_deliveries == 1
                replayed_join_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                replayed_join_items = cast(
                    list[dict[str, Any]],
                    replayed_join_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"] == "study_room_user_joined"
                        for item in replayed_join_items
                    )
                    == 2
                )

                async with session_maker() as session:
                    removed_event_id = await session.scalar(
                        sa.select(OutboxEvent.id)
                        .where(
                            OutboxEvent.event_type
                            == event_type_for(
                                study_domain.UserRemovedFromStudyRoom
                            )
                        )
                        .order_by(OutboxEvent.id.desc())
                        .offset(1)
                        .limit(1)
                    )
                assert removed_event_id is not None
                await _requeue_completed_delivery(
                    session_maker,
                    event_id=removed_event_id,
                    handler_name=(
                        "src.modules.notifications.application.event_handlers:"
                        "notify_study_room_user_removed_by_admin"
                    ),
                )
                removed_replay = await consumer.run_once()
                assert removed_replay.completed_deliveries == 1
                replayed_removed_owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                replayed_removed_owner_items = cast(
                    list[dict[str, Any]],
                    replayed_removed_owner_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"] == "study_room_user_removed_by_admin"
                        for item in replayed_removed_owner_items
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

                legacy_left_event = study_domain.UserLeftStudyRoom(
                    room_id=study_domain.RoomId(UUID(room_id)),
                    user_id=study_domain.UserId(outsider_id),
                    owner_id=None,
                )
                legacy_removed_event = study_domain.UserRemovedFromStudyRoom(
                    room_id=study_domain.RoomId(UUID(room_id)),
                    user_id=study_domain.UserId(outsider_id),
                    removed_by=study_domain.UserId(admin_id),
                    owner_id=None,
                )
                async with session_maker.begin() as session:
                    await OutboxWriter(PostgresEventRepo()).write(
                        session=session,
                        events=(legacy_left_event, legacy_removed_event),
                        schema_version=1,
                    )
                legacy_membership_result = await consumer.run_once()
                assert legacy_membership_result.dead_lettered_events == 0
                legacy_membership_owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                legacy_membership_owner_items = cast(
                    list[dict[str, Any]],
                    legacy_membership_owner_page.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"] == "study_room_user_left"
                        for item in legacy_membership_owner_items
                    )
                    == 1
                )
                assert (
                    sum(
                        item["kind"] == "study_room_user_removed_by_admin"
                        for item in legacy_membership_owner_items
                    )
                    == 1
                )

                legacy_joined_event = study_domain.UserJoinedStudyRoom(
                    room_id=study_domain.RoomId(UUID(room_id)),
                    user_id=study_domain.UserId(outsider_id),
                )
                async with session_maker.begin() as session:
                    await OutboxWriter(PostgresEventRepo()).write(
                        session=session,
                        events=(legacy_joined_event,),
                        schema_version=1,
                    )
                legacy_joined_result = await consumer.run_once()
                assert legacy_joined_result.dead_lettered_events == 0
                owner_after_legacy_join = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                owner_after_legacy_join_items = cast(
                    list[dict[str, Any]],
                    owner_after_legacy_join.json()["data"]["items"],
                )
                assert (
                    sum(
                        item["kind"] == "study_room_user_joined"
                        for item in owner_after_legacy_join_items
                    )
                    == 2
                )

                unauthenticated_bulk_read = await client.put(
                    "/v1/notifications/read-all"
                )
                assert unauthenticated_bulk_read.status_code == 401
                unavailable_recipient_bulk_read = await client.put(
                    "/v1/notifications/read-all", headers=_headers(uuid4())
                )
                assert unavailable_recipient_bulk_read.status_code == 404

                async with session_maker() as session:
                    original_read_at = await session.scalar(
                        sa.select(NotificationReadReceiptModel.read_at).where(
                            NotificationReadReceiptModel.notification_id
                            == UUID(notification_id),
                            NotificationReadReceiptModel.recipient_id == owner_id,
                        )
                    )
                assert original_read_at is not None

                requester_before_bulk = await client.get(
                    "/v1/notifications", headers=second_requester_headers
                )
                requester_before_bulk_items = requester_before_bulk.json()["data"][
                    "items"
                ]
                assert requester_before_bulk_items

                bulk_read = await client.put(
                    "/v1/notifications/read-all", headers=owner_headers
                )
                assert bulk_read.status_code == 200
                assert bulk_read.json()["data"] is None
                repeated_bulk_read = await client.put(
                    "/v1/notifications/read-all", headers=owner_headers
                )
                assert repeated_bulk_read.status_code == 200

                owner_after_bulk = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                owner_after_bulk_items = owner_after_bulk.json()["data"]["items"]
                assert owner_after_bulk_items
                assert all(item["is_read"] for item in owner_after_bulk_items)
                requester_after_bulk = await client.get(
                    "/v1/notifications", headers=second_requester_headers
                )
                assert (
                    requester_after_bulk.json()["data"]["items"]
                    == requester_before_bulk_items
                )

                async with session_maker() as session:
                    preserved_read_at = await session.scalar(
                        sa.select(NotificationReadReceiptModel.read_at).where(
                            NotificationReadReceiptModel.notification_id
                            == UUID(notification_id),
                            NotificationReadReceiptModel.recipient_id == owner_id,
                        )
                    )
                assert preserved_read_at == original_read_at

                new_after_bulk_event = study_domain.UserJoinedStudyRoom(
                    room_id=study_domain.RoomId(UUID(room_id)),
                    user_id=study_domain.UserId(outsider_id),
                    owner_id=study_domain.UserId(owner_id),
                )
                async with session_maker.begin() as session:
                    await OutboxWriter(PostgresEventRepo()).write(
                        session=session,
                        events=(new_after_bulk_event,),
                        schema_version=1,
                    )
                new_after_bulk_result = await consumer.run_once()
                assert new_after_bulk_result.dead_lettered_events == 0
                after_bulk_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                after_bulk_items = after_bulk_page.json()["data"]["items"]
                assert after_bulk_items[0]["kind"] == "study_room_user_joined"
                assert after_bulk_items[0]["is_read"] is False
                unread_only_page = await client.get(
                    "/v1/notifications?unread_only=true&limit=1",
                    headers=owner_headers,
                )
                unread_only_data = unread_only_page.json()["data"]
                assert len(unread_only_data["items"]) == 1
                assert unread_only_data["items"][0]["is_read"] is False
                assert unread_only_data["next_cursor"] is None

                second_after_bulk_event = study_domain.UserJoinedStudyRoom(
                    room_id=study_domain.RoomId(UUID(room_id)),
                    user_id=study_domain.UserId(outsider_id),
                    owner_id=study_domain.UserId(owner_id),
                )
                async with session_maker.begin() as session:
                    await OutboxWriter(PostgresEventRepo()).write(
                        session=session,
                        events=(second_after_bulk_event,),
                        schema_version=1,
                    )
                second_after_bulk_result = await consumer.run_once()
                assert second_after_bulk_result.dead_lettered_events == 0
                unread_only_page = await client.get(
                    "/v1/notifications?unread_only=true&limit=1",
                    headers=owner_headers,
                )
                unread_only_data = unread_only_page.json()["data"]
                assert unread_only_data["next_cursor"] is not None
                unread_only_next_page = await client.get(
                    "/v1/notifications"
                    f"?unread_only=true&limit=1&cursor={unread_only_data['next_cursor']}",
                    headers=owner_headers,
                )
                unread_only_next_items = unread_only_next_page.json()["data"][
                    "items"
                ]
                assert unread_only_next_items
                assert all(not item["is_read"] for item in unread_only_next_items)

                async def deliver_counselor_event(
                    event: counselor_domain.StudentInvitedCounselor
                    | counselor_domain.StudentInvitationAccepted
                    | counselor_domain.StudentInvitationRejected
                    | counselor_domain.StudentInvitationCancelled,
                ) -> None:
                    async with session_maker.begin() as session:
                        await OutboxWriter(PostgresEventRepo()).write(
                            session=session,
                            events=(event,),
                            schema_version=1,
                        )
                    result = await consumer.run_once()
                    assert result.dead_lettered_events == 0
                    assert result.dead_lettered_deliveries == 0

                student_invitation_id = counselor_domain.InvitationId(uuid4())
                await deliver_counselor_event(
                    counselor_domain.StudentInvitedCounselor(
                        invitation_id=student_invitation_id,
                        counselor_id=counselor_domain.CounselorId(owner_id),
                        student_id=counselor_domain.StudentId(requester_id),
                    )
                )
                owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                received_item = next(
                    item
                    for item in owner_page.json()["data"]["items"]
                    if item["metadata"].get("invitation_id")
                    == str(student_invitation_id)
                )
                assert received_item["kind"] == "student_invitation_received"
                assert received_item["metadata"]["student_id"] == str(requester_id)
                assert received_item["action_status"] == "pending"

                accepted_student_event = counselor_domain.StudentInvitationAccepted(
                    invitation_id=student_invitation_id,
                    counselor_id=counselor_domain.CounselorId(owner_id),
                    student_id=counselor_domain.StudentId(requester_id),
                )
                await deliver_counselor_event(accepted_student_event)
                await deliver_counselor_event(accepted_student_event)
                owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                received_item = next(
                    item
                    for item in owner_page.json()["data"]["items"]
                    if item["metadata"].get("invitation_id")
                    == str(student_invitation_id)
                )
                assert received_item["action_status"] == "accepted"
                assert received_item["is_read"] is True
                requester_page = await client.get(
                    "/v1/notifications", headers=requester_headers
                )
                student_answer = next(
                    item
                    for item in requester_page.json()["data"]["items"]
                    if item["kind"] == "student_invitation_answered"
                    and item["metadata"].get("invitation_id")
                    == str(student_invitation_id)
                )
                assert student_answer["metadata"] == {
                    "invitation_id": str(student_invitation_id),
                    "counselor_id": str(owner_id),
                    "decision": "accepted",
                }
                assert student_answer["action_status"] is None

                student_rejected_id = counselor_domain.InvitationId(uuid4())
                await deliver_counselor_event(
                    counselor_domain.StudentInvitedCounselor(
                        invitation_id=student_rejected_id,
                        counselor_id=counselor_domain.CounselorId(owner_id),
                        student_id=counselor_domain.StudentId(requester_id),
                    )
                )
                await deliver_counselor_event(
                    counselor_domain.StudentInvitationRejected(
                        invitation_id=student_rejected_id,
                        counselor_id=counselor_domain.CounselorId(owner_id),
                        student_id=counselor_domain.StudentId(requester_id),
                    )
                )
                requester_page = await client.get(
                    "/v1/notifications", headers=requester_headers
                )
                rejected_student_answer = next(
                    item
                    for item in requester_page.json()["data"]["items"]
                    if item["kind"] == "student_invitation_answered"
                    and item["metadata"].get("invitation_id")
                    == str(student_rejected_id)
                )
                assert rejected_student_answer["metadata"]["decision"] == "rejected"

                student_canceled_id = counselor_domain.InvitationId(uuid4())
                await deliver_counselor_event(
                    counselor_domain.StudentInvitedCounselor(
                        invitation_id=student_canceled_id,
                        counselor_id=counselor_domain.CounselorId(owner_id),
                        student_id=counselor_domain.StudentId(requester_id),
                    )
                )
                await deliver_counselor_event(
                    counselor_domain.StudentInvitationCancelled(
                        invitation_id=student_canceled_id,
                        counselor_id=counselor_domain.CounselorId(owner_id),
                        student_id=counselor_domain.StudentId(requester_id),
                    )
                )
                owner_page = await client.get(
                    "/v1/notifications", headers=owner_headers
                )
                canceled_student_item = next(
                    item
                    for item in owner_page.json()["data"]["items"]
                    if item["metadata"].get("invitation_id")
                    == str(student_canceled_id)
                )
                assert canceled_student_item["action_status"] == "canceled"
                assert canceled_student_item["is_read"] is True

                schema = app.openapi()
                properties = cast(
                    dict[str, Any],
                    schema["components"]["schemas"]["NotificationOut"]["properties"],
                )
                assert "title" not in properties
                assert "body" not in properties
                assert "action_status" in properties
                action_status_schema = cast(
                    dict[str, Any], properties["action_status"]
                )
                assert action_status_schema["anyOf"][0]["$ref"].endswith(
                    "/NotificationActionStatus"
                )
                assert set(
                    schema["components"]["schemas"]["NotificationActionStatus"][
                        "enum"
                    ]
                ) == {"pending", "accepted", "rejected", "canceled"}
                kind_values = cast(
                    list[str],
                    schema["components"]["schemas"]["NotificationKind"]["enum"],
                )
                assert {
                    "student_invitation_received",
                    "student_invitation_answered",
                    "study_room_user_joined",
                    "study_room_user_left",
                    "study_room_user_removed_by_admin",
                    "study_room_join_request_rejected",
                    "study_room_join_request_rejected_by_admin",
                } <= set(kind_values)
                bulk_operation = app.openapi()["paths"][
                    "/v1/notifications/read-all"
                ]["put"]
                assert set(bulk_operation["responses"]) == {"200", "401", "404"}
                list_operation = app.openapi()["paths"]["/v1/notifications"]["get"]
                list_parameters = {
                    parameter["name"]: parameter
                    for parameter in list_operation["parameters"]
                }
                assert list_parameters["unread_only"]["schema"]["default"] is False
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
