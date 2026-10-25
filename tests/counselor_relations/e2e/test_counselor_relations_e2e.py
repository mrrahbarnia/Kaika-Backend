import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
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
from src.modules.counselor_relations import application as relations_application
from src.modules.counselor_relations import domain as relations_domain
from src.modules.counselor_relations.infra import CounselorRelationRepository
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
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    LearningDirectoryRepository,
    get_bundled_directory_manifests,
)
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from .support import ContainerEndpoints

DIRECTORY_MANIFESTS = get_bundled_directory_manifests()
DEFAULT_CURRICULUM_ID = DIRECTORY_MANIFESTS.academic.curricula[0].curriculum_id


def _configure_environment(endpoints: ContainerEndpoints) -> None:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    _configure_environment(endpoints)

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
    first_name: str | None = None,
    last_name: str | None = None,
    curriculum_id: UUID | None = None,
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
                    ProfileModel.first_name: first_name or f"First-{str(user_id)[:6]}",
                    ProfileModel.last_name: last_name or f"Last-{str(user_id)[:6]}",
                    ProfileModel.avatar: f"avatar-{str(user_id)[:6]}",
                    ProfileModel.curriculum_id: (
                        identity_domain.CurriculumId(
                            curriculum_id or DEFAULT_CURRICULUM_ID
                        )
                        if role is identity_domain.PlatformRole.USER
                        else None
                    ),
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
        directory = LearningDirectoryBootstrapService(
            repo=LearningDirectoryRepository(),
            session_maker=session_maker,
            outbox_writer=OutboxWriter(PostgresEventRepo()),
        )
        await directory.seed_required_data()
        await directory.reconcile(
            catalog_manifest=DIRECTORY_MANIFESTS.catalog,
            instructor_manifest=DIRECTORY_MANIFESTS.instructors,
            resource_manifest=DIRECTORY_MANIFESTS.resources,
            academic_manifest=DIRECTORY_MANIFESTS.academic,
        )

        counselor_one, counselor_two, admin = uuid4(), uuid4(), uuid4()
        student, rejected_student, race_student = uuid4(), uuid4(), uuid4()
        admin_student, cancel_student = uuid4(), uuid4()
        pending_student = uuid4()
        users = (
            (counselor_one, "+989120000001", identity_domain.PlatformRole.COUNSELOR),
            (counselor_two, "+989120000002", identity_domain.PlatformRole.COUNSELOR),
            (admin, "+989120000003", identity_domain.PlatformRole.ADMIN),
            (student, "+989120000004", identity_domain.PlatformRole.USER),
            (rejected_student, "+989120000005", identity_domain.PlatformRole.USER),
            (race_student, "+989120000006", identity_domain.PlatformRole.USER),
            (admin_student, "+989120000008", identity_domain.PlatformRole.USER),
            (cancel_student, "+989120000009", identity_domain.PlatformRole.USER),
        )
        for user_id, phone_number, role in users:
            await _seed_user(
                session_maker,
                user_id=user_id,
                phone_number=phone_number,
                role=role,
                first_name="علي" if user_id == student else None,
                last_name="كريمي" if user_id == student else None,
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
        cancel_student_headers = _headers(
            cancel_student, identity_domain.PlatformRole.USER
        )

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                lookup = await client.post(
                    "/v1/users/lookup",
                    headers=student_headers,
                    json={"phone_number": "09120000001"},
                )
                assert lookup.status_code == 200
                assert lookup.json()["data"]["user_id"] == str(counselor_one)
                assert set(lookup.json()["data"]) == {
                    "user_id",
                    "avatar",
                    "full_name",
                }
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=student_headers,
                        json={"phone_number": "+989120000003"},
                    )
                ).status_code == 200
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=counselor_one_headers,
                        json={"phone_number": "+989120000001"},
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=admin_headers,
                        json={"phone_number": "+989120000001"},
                    )
                ).status_code == 403
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=student_headers,
                        json={"phone_number": "+989120000005"},
                    )
                ).status_code == 404
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=student_headers,
                        json={"phone_number": "+989120000007"},
                    )
                ).status_code == 404
                assert (
                    await client.post(
                        "/v1/users/lookup",
                        headers=student_headers,
                        json={"phone_number": "invalid"},
                    )
                ).status_code == 400

                # Verify rate limit: limit is 5 requests per window.
                # student_headers has made exactly 5 requests (2x 200, 2x 404, 1x 400).
                # The 6th request by this student must be rate limited (429):
                rate_limited = await client.post(
                    "/v1/users/lookup",
                    headers=student_headers,
                    json={"phone_number": "09120000001"},
                )
                assert rate_limited.status_code == 429

                # Another student (rejected_student) has their own rate limit quota:
                other_student_lookup = await client.post(
                    "/v1/users/lookup",
                    headers=rejected_headers,
                    json={"phone_number": "09120000001"},
                )
                assert other_student_lookup.status_code == 200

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
                        headers=counselor_one_headers,
                        json={"counselor_user_id": str(counselor_two)},
                    )
                ).status_code == 403
                assert (
                    await client.get(
                        "/v1/counselor-relations/invitations/sent",
                        headers=counselor_one_headers,
                    )
                ).status_code == 403
                for unavailable_counselor_id in (
                    student,
                    pending_student,
                    uuid4(),
                ):
                    unavailable = await client.post(
                        "/v1/counselor-relations/invitations",
                        headers=rejected_headers,
                        json={
                            "counselor_user_id": str(unavailable_counselor_id)
                        },
                    )
                    assert unavailable.status_code == 404

                admin_invitation = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=admin_student_headers,
                    json={"counselor_user_id": str(admin)},
                )
                assert admin_invitation.status_code == 201
                assert admin_invitation.json()["data"]["counselor_id"] == str(admin)
                admin_invitation_id = admin_invitation.json()["data"]["invitation_id"]

                admin_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=admin_headers,
                )
                assert admin_received.status_code == 200
                assert [
                    item["invitation_id"]
                    for item in admin_received.json()["data"]["items"]
                ] == [admin_invitation_id]

                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{admin_invitation_id}/accept",
                        headers=admin_headers,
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
                    == "An eligible student account is required."
                )
                assert (
                    app.openapi()["paths"]["/v1/counselor-relations/invitations/sent"][
                        "get"
                    ]["responses"]["403"]["description"]
                    == "A student account is required."
                )
                sent_operation: dict[str, Any] = app.openapi()["paths"][
                    "/v1/counselor-relations/invitations/sent"
                ]["get"]
                sent_parameters: list[dict[str, Any]] = sent_operation["parameters"]
                status_parameter = next(
                    parameter
                    for parameter in sent_parameters
                    if parameter["name"] == "status"
                )
                assert status_parameter["required"] is False
                assert app.openapi()["components"]["schemas"]["InvitationStatus"][
                    "enum"
                ] == ["pending", "accepted", "rejected", "cancelled", "disconnected"]
                received_operation: dict[str, Any] = app.openapi()["paths"][
                    "/v1/counselor-relations/invitations/received"
                ]["get"]
                received_parameters: list[dict[str, Any]] = received_operation[
                    "parameters"
                ]
                received_status_parameter = next(
                    parameter
                    for parameter in received_parameters
                    if parameter["name"] == "status"
                )
                assert received_status_parameter["required"] is False
                assert "default" not in received_status_parameter["schema"]
                received_text_parameter = next(
                    parameter
                    for parameter in received_parameters
                    if parameter["name"] == "text"
                )
                assert received_text_parameter["required"] is False
                received_text_variants: list[dict[str, Any]] = (
                    received_text_parameter["schema"]["anyOf"]
                )
                assert any(
                    variant.get("maxLength") == 255
                    for variant in received_text_variants
                )
                received_item_schema: dict[str, Any] = app.openapi()["components"][
                    "schemas"
                ]["ReceivedInvitationOut"]
                assert {"full_name", "curriculum_id"} <= set(
                    received_item_schema["properties"]
                )

                first = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=student_headers,
                    json={"counselor_user_id": str(counselor_one)},
                )
                assert first.status_code == 201
                first_id = first.json()["data"]["invitation_id"]
                duplicate = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=student_headers,
                    json={"counselor_user_id": str(counselor_one)},
                )
                assert duplicate.status_code == 409
                second = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=student_headers,
                    json={"counselor_user_id": str(counselor_two)},
                )
                assert second.status_code == 201
                second_id = second.json()["data"]["invitation_id"]

                sent = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=student_headers,
                )
                received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                )
                assert sent.status_code == 200
                assert len(sent.json()["data"]["items"]) == 2
                assert {item["status"] for item in sent.json()["data"]["items"]} == {
                    "pending"
                }
                assert len(received.json()["data"]["items"]) == 1
                received_item: dict[str, Any] = received.json()["data"]["items"][0]
                assert received_item["full_name"] == "علي كريمي"
                assert received_item["curriculum_id"] == str(DEFAULT_CURRICULUM_ID)
                normalized_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"text": "  علی   کری  "},
                )
                assert normalized_received.status_code == 200
                assert normalized_received.json()["data"] == received.json()["data"]
                unmatched_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"text": "not-a-student"},
                )
                assert unmatched_received.status_code == 200
                assert unmatched_received.json()["data"]["items"] == []
                overlong_received_text = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"text": "x" * 256},
                )
                assert overlong_received_text.status_code == 422
                explicit_pending_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"status": "pending"},
                )
                assert explicit_pending_received.status_code == 200
                assert (
                    explicit_pending_received.json()["data"] == received.json()["data"]
                )
                invalid_received_status = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"status": "unknown"},
                )
                assert invalid_received_status.status_code == 422
                invalid_status = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=student_headers,
                    params={"status": "unknown"},
                )
                assert invalid_status.status_code == 422

                first_pending_page = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=student_headers,
                    params={"status": "pending", "limit": 1},
                )
                assert first_pending_page.status_code == 200
                assert len(first_pending_page.json()["data"]["items"]) == 1
                assert first_pending_page.json()["data"]["next_cursor"] is not None
                second_pending_page = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=student_headers,
                    params={
                        "status": "pending",
                        "limit": 1,
                        "cursor": first_pending_page.json()["data"]["next_cursor"],
                    },
                )
                assert second_pending_page.status_code == 200
                assert second_pending_page.json()["data"]["next_cursor"] is None
                assert {
                    first_pending_page.json()["data"]["items"][0]["invitation_id"],
                    second_pending_page.json()["data"]["items"][0]["invitation_id"],
                } == {first_id, second_id}

                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{first_id}/accept",
                        headers=counselor_two_headers,
                    )
                ).status_code == 403

                decisions = await asyncio.gather(
                    client.post(
                        f"/v1/counselor-relations/invitations/{first_id}/accept",
                        headers=counselor_one_headers,
                    ),
                    client.post(
                        f"/v1/counselor-relations/invitations/{second_id}/accept",
                        headers=counselor_two_headers,
                    ),
                )
                assert sorted(response.status_code for response in decisions) == [
                    200,
                    409,
                ]
                counselor_one_history = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                )
                assert [
                    item["invitation_id"]
                    for item in counselor_one_history.json()["data"]["items"]
                ] == [first_id]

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
                    response_data: dict[str, Any] = response.json()["data"]
                    assert response_data["total_count"] == len(response_data["items"])
                    assigned_counts.append(response_data["total_count"])
                assert sorted(assigned_counts) == [0, 1]
                winning_headers = (
                    counselor_one_headers
                    if assigned_data["counselor_id"] == str(counselor_one)
                    else counselor_two_headers
                )
                losing_headers = (
                    counselor_two_headers
                    if assigned_data["counselor_id"] == str(counselor_one)
                    else counselor_one_headers
                )
                winning_invitation_id = (
                    first_id
                    if assigned_data["counselor_id"] == str(counselor_one)
                    else second_id
                )
                losing_invitation_id = (
                    second_id if winning_invitation_id == first_id else first_id
                )
                accepted_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=winning_headers,
                    params={"status": "accepted"},
                )
                assert [
                    item["invitation_id"]
                    for item in accepted_received.json()["data"]["items"]
                ] == [winning_invitation_id]
                cancelled_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=losing_headers,
                    params={"status": "cancelled"},
                )
                assert [
                    item["invitation_id"]
                    for item in cancelled_received.json()["data"]["items"]
                ] == [losing_invitation_id]
                sent_history = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=student_headers,
                )
                assert sent_history.status_code == 200
                history_status_by_id: dict[str, str] = {
                    item["invitation_id"]: item["status"]
                    for item in sent_history.json()["data"]["items"]
                }
                assert history_status_by_id == {
                    winning_invitation_id: "accepted",
                    losing_invitation_id: "cancelled",
                }
                for invitation_status, expected_id in (
                    ("accepted", winning_invitation_id),
                    ("cancelled", losing_invitation_id),
                ):
                    filtered_history = await client.get(
                        "/v1/counselor-relations/invitations/sent",
                        headers=student_headers,
                        params={"status": invitation_status},
                    )
                    assert filtered_history.status_code == 200
                    assert [
                        item["invitation_id"]
                        for item in filtered_history.json()["data"]["items"]
                    ] == [expected_id]
                pending_history = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=student_headers,
                    params={"status": "pending"},
                )
                assert pending_history.status_code == 200
                assert pending_history.json()["data"]["items"] == []
                assigned_students = await client.get(
                    "/v1/counselor-relations/students", headers=winning_headers
                )
                assert assigned_students.status_code == 200
                assert assigned_students.json()["data"]["total_count"] == 1
                assert assigned_students.json()["data"]["items"] == [
                    {
                        "counselor_id": assigned_data["counselor_id"],
                        "student_id": str(student),
                        "full_name": "علي كريمي",
                        "curriculum_id": str(DEFAULT_CURRICULUM_ID),
                        "assigned_at": assigned_data["assigned_at"],
                    }
                ]

                normalized_name_match = await client.get(
                    "/v1/counselor-relations/students",
                    headers=winning_headers,
                    params={"text": "  علی   کری  "},
                )
                assert normalized_name_match.status_code == 200
                assert normalized_name_match.json()["data"]["total_count"] == 1
                assert [
                    item["student_id"]
                    for item in normalized_name_match.json()["data"]["items"]
                ] == [str(student)]
                no_name_match = await client.get(
                    "/v1/counselor-relations/students",
                    headers=winning_headers,
                    params={"text": "not-a-student"},
                )
                assert no_name_match.json()["data"]["items"] == []
                assert no_name_match.json()["data"]["total_count"] == 0

                default_curriculum = next(
                    item
                    for item in DIRECTORY_MANIFESTS.academic.curricula
                    if item.curriculum_id == DEFAULT_CURRICULUM_ID
                )
                other_curriculum = next(
                    item
                    for item in DIRECTORY_MANIFESTS.academic.curricula
                    if item.grade_id != default_curriculum.grade_id
                )
                grade_match = await client.get(
                    "/v1/counselor-relations/students",
                    headers=winning_headers,
                    params=[
                        ("grade_ids", str(other_curriculum.grade_id)),
                        ("grade_ids", str(default_curriculum.grade_id)),
                    ],
                )
                assert grade_match.status_code == 200
                assert grade_match.json()["data"]["total_count"] == 1
                assert [
                    item["student_id"]
                    for item in grade_match.json()["data"]["items"]
                ] == [str(student)]
                invalid_grade = await client.get(
                    "/v1/counselor-relations/students",
                    headers=winning_headers,
                    params={"grade_ids": str(uuid4())},
                )
                assert invalid_grade.status_code == 422

                changed_curriculum = await client.put(
                    "/v1/users/me/curriculum",
                    headers=student_headers,
                    json={"curriculum_id": str(other_curriculum.curriculum_id)},
                )
                assert changed_curriculum.status_code == 200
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
                consumed = await consumer.run_once()
                assert consumed.completed_deliveries >= 1
                for _ in range(3):
                    await asyncio.sleep(0.02)
                    follow_up = await consumer.run_once()
                    assert follow_up.dead_lettered_events == 0
                    assert follow_up.dead_lettered_deliveries == 0
                winning_notifications = await client.get(
                    "/v1/notifications", headers=winning_headers
                )
                winning_invitation_notification = next(
                    item
                    for item in winning_notifications.json()["data"]["items"]
                    if item["metadata"].get("invitation_id")
                    == winning_invitation_id
                )
                assert winning_invitation_notification["kind"] == (
                    "student_invitation_received"
                )
                assert winning_invitation_notification["action_status"] == "accepted"
                assert winning_invitation_notification["is_read"] is True
                losing_notifications = await client.get(
                    "/v1/notifications", headers=losing_headers
                )
                losing_invitation_notification = next(
                    item
                    for item in losing_notifications.json()["data"]["items"]
                    if item["metadata"].get("invitation_id") == losing_invitation_id
                )
                assert losing_invitation_notification["action_status"] == "canceled"
                assert losing_invitation_notification["is_read"] is True
                student_notifications = await client.get(
                    "/v1/notifications", headers=student_headers
                )
                student_answer_notification = next(
                    item
                    for item in student_notifications.json()["data"]["items"]
                    if item["metadata"].get("invitation_id")
                    == winning_invitation_id
                )
                assert student_answer_notification["kind"] == (
                    "student_invitation_answered"
                )
                assert student_answer_notification["metadata"] == {
                    "invitation_id": winning_invitation_id,
                    "counselor_id": assigned_data["counselor_id"],
                    "decision": "accepted",
                }
                changed_grade_match = await client.get(
                    "/v1/counselor-relations/students",
                    headers=winning_headers,
                    params={"grade_ids": str(other_curriculum.grade_id)},
                )
                assert [
                    item["curriculum_id"]
                    for item in changed_grade_match.json()["data"]["items"]
                ] == [str(other_curriculum.curriculum_id)]

                projection_service = (
                    relations_application.StudentProfileProjectionService(
                        repo=CounselorRelationRepository(),
                        session_maker=session_maker,
                    )
                )
                newest_at = datetime.now(UTC)
                newest_event_id = uuid4()
                await projection_service.project_changed_profile(
                    event_id=newest_event_id,
                    student_id=relations_domain.StudentId(student),
                    first_name="زهرا",
                    last_name="کریمی",
                    curriculum_id=relations_domain.CurriculumId(
                        other_curriculum.curriculum_id
                    ),
                    occurred_at=newest_at,
                )
                await projection_service.project_changed_profile(
                    event_id=newest_event_id,
                    student_id=relations_domain.StudentId(student),
                    first_name="زهرا",
                    last_name="کریمی",
                    curriculum_id=relations_domain.CurriculumId(
                        other_curriculum.curriculum_id
                    ),
                    occurred_at=newest_at,
                )
                await projection_service.project_changed_profile(
                    event_id=uuid4(),
                    student_id=relations_domain.StudentId(student),
                    first_name="Stale",
                    last_name="Name",
                    curriculum_id=relations_domain.CurriculumId(
                        DEFAULT_CURRICULUM_ID
                    ),
                    occurred_at=newest_at - timedelta(seconds=1),
                )
                newest_profile = await client.get(
                    "/v1/counselor-relations/students",
                    headers=winning_headers,
                    params={"text": "زهرا"},
                )
                assert [
                    item["full_name"]
                    for item in newest_profile.json()["data"]["items"]
                ] == ["زهرا کریمی"]
                assert (
                    await client.post(
                        "/v1/counselor-relations/invitations",
                        headers=student_headers,
                        json={"counselor_user_id": str(counselor_one)},
                    )
                ).status_code == 409

                operation = app.openapi()["paths"][
                    "/v1/counselor-relations/students"
                ]["get"]
                assert operation["summary"] == "List assigned students"
                assert set(operation["responses"]) >= {
                    "200",
                    "400",
                    "401",
                    "403",
                    "422",
                }
                assignment_page_schema: dict[str, Any] = app.openapi()["components"][
                    "schemas"
                ]["AssignmentPageOut"]
                assert "total_count" in assignment_page_schema["required"]
                assert assignment_page_schema["properties"]["total_count"] == {
                    "description": (
                        "Total assigned students matching the filters before "
                        "pagination."
                    ),
                    "minimum": 0,
                    "title": "Total Count",
                    "type": "integer",
                }
                for path, method in (
                    ("/v1/counselor-relations/invitations", "post"),
                    ("/v1/counselor-relations/invitations/sent", "get"),
                    ("/v1/counselor-relations/invitations/received", "get"),
                    (
                        "/v1/counselor-relations/invitations/{invitation_id}/accept",
                        "post",
                    ),
                    (
                        "/v1/counselor-relations/invitations/{invitation_id}/reject",
                        "post",
                    ),
                    (
                        "/v1/counselor-relations/invitations/{invitation_id}/cancel",
                        "post",
                    ),
                ):
                    invitation_operation = app.openapi()["paths"][path][method]
                    assert invitation_operation["summary"]
                    assert "422" in invitation_operation["responses"]

                # Test cancellation flow
                cancelled_invite = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=cancel_student_headers,
                    json={"counselor_user_id": str(counselor_two)},
                )
                assert cancelled_invite.status_code == 201
                cancelled_id = cancelled_invite.json()["data"]["invitation_id"]

                # Counselor cannot cancel
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{cancelled_id}/cancel",
                        headers=counselor_two_headers,
                    )
                ).status_code == 403

                # Admin cannot cancel
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{cancelled_id}/cancel",
                        headers=admin_headers,
                    )
                ).status_code == 403

                # Different student gets 404 (prevent ID enumeration)
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{cancelled_id}/cancel",
                        headers=rejected_headers,
                    )
                ).status_code == 404

                # Non-existent invitation gets 404
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{uuid4()}/cancel",
                        headers=cancel_student_headers,
                    )
                ).status_code == 404

                # Owning student successfully cancels
                cancel_resp = await client.post(
                    f"/v1/counselor-relations/invitations/{cancelled_id}/cancel",
                    headers=cancel_student_headers,
                )
                assert cancel_resp.status_code == 200
                assert cancel_resp.json()["data"]["status"] == "cancelled"
                assert cancel_resp.json()["data"]["decided_at"] is not None

                # Canceling again returns 409 Conflict
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{cancelled_id}/cancel",
                        headers=cancel_student_headers,
                    )
                ).status_code == 409

                # Counselor trying to accept a cancelled invitation returns 409 Conflict
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{cancelled_id}/accept",
                        headers=counselor_two_headers,
                    )
                ).status_code == 409

                # Outbox event consumption for StudentInvitationCancelled
                cancelled_consumed = await consumer.run_once()
                assert cancelled_consumed.dead_lettered_events == 0
                assert cancelled_consumed.dead_lettered_deliveries == 0

                rejected = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=rejected_headers,
                    json={"counselor_user_id": str(counselor_one)},
                )
                rejected_id = rejected.json()["data"]["invitation_id"]
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{rejected_id}/reject",
                        headers=counselor_one_headers,
                    )
                ).status_code == 200
                rejected_consumed = await consumer.run_once()
                assert rejected_consumed.dead_lettered_events == 0
                assert rejected_consumed.dead_lettered_deliveries == 0
                for _ in range(3):
                    await asyncio.sleep(0.02)
                    rejected_follow_up = await consumer.run_once()
                    assert rejected_follow_up.dead_lettered_events == 0
                    assert rejected_follow_up.dead_lettered_deliveries == 0
                rejected_student_notifications = await client.get(
                    "/v1/notifications", headers=rejected_headers
                )
                rejected_answer_notification = next(
                    item
                    for item in rejected_student_notifications.json()["data"]["items"]
                    if item["metadata"].get("invitation_id") == rejected_id
                )
                assert rejected_answer_notification["metadata"]["decision"] == (
                    "rejected"
                )
                rejected_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"status": "rejected"},
                )
                assert [
                    item["invitation_id"]
                    for item in rejected_received.json()["data"]["items"]
                ] == [rejected_id]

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

                reinvited = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=rejected_headers,
                    json={"counselor_user_id": str(counselor_one)},
                )
                assert reinvited.status_code == 201
                reinvited_id = reinvited.json()["data"]["invitation_id"]
                rejected_history = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=rejected_headers,
                )
                rejected_history_status_by_id: dict[str, str] = {
                    item["invitation_id"]: item["status"]
                    for item in rejected_history.json()["data"]["items"]
                }
                assert rejected_history_status_by_id == {
                    rejected_id: "rejected",
                    reinvited_id: "pending",
                }
                rejected_only = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=rejected_headers,
                    params={"status": "rejected"},
                )
                assert [
                    item["invitation_id"]
                    for item in rejected_only.json()["data"]["items"]
                ] == [rejected_id]
                default_received = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                )
                assert [
                    item["invitation_id"]
                    for item in default_received.json()["data"]["items"]
                ] == [reinvited_id, rejected_id, first_id]
                first_received_page = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params={"limit": 1},
                )
                assert [
                    item["invitation_id"]
                    for item in first_received_page.json()["data"]["items"]
                ] == [reinvited_id]
                received_cursor = first_received_page.json()["data"]["next_cursor"]
                assert received_cursor is not None
                second_received_params: dict[str, str | int] = {
                    "cursor": received_cursor,
                    "limit": 1,
                }
                second_received_page = await client.get(
                    "/v1/counselor-relations/invitations/received",
                    headers=counselor_one_headers,
                    params=second_received_params,
                )
                assert [
                    item["invitation_id"]
                    for item in second_received_page.json()["data"]["items"]
                ] == [rejected_id]
                assert (
                    await client.post(
                        f"/v1/counselor-relations/invitations/{reinvited_id}/accept",
                        headers=counselor_one_headers,
                    )
                ).status_code == 200

                race_first = await client.post(
                    "/v1/counselor-relations/invitations",
                    headers=race_headers,
                    json={"counselor_user_id": str(counselor_one)},
                )
                race_first_id = race_first.json()["data"]["invitation_id"]
                invite_result, accept_result = await asyncio.gather(
                    client.post(
                        "/v1/counselor-relations/invitations",
                        headers=race_headers,
                        json={"counselor_user_id": str(counselor_two)},
                    ),
                    client.post(
                        f"/v1/counselor-relations/invitations/{race_first_id}/accept",
                        headers=counselor_one_headers,
                    ),
                )
                assert accept_result.status_code == 200
                assert invite_result.status_code in (201, 409)
                race_inbox = await client.get(
                    "/v1/counselor-relations/invitations/sent",
                    headers=race_headers,
                )
                race_status_by_id: dict[str, str] = {
                    item["invitation_id"]: item["status"]
                    for item in race_inbox.json()["data"]["items"]
                }
                assert race_status_by_id[race_first_id] == "accepted"
                if invite_result.status_code == 201:
                    assert (
                        race_status_by_id[invite_result.json()["data"]["invitation_id"]]
                        == "cancelled"
                    )
                else:
                    assert len(race_status_by_id) == 1

                first_student_page = await client.get(
                    "/v1/counselor-relations/students",
                    headers=counselor_one_headers,
                    params={"text": "First", "limit": 1},
                )
                assert first_student_page.status_code == 200
                first_student_page_data: dict[str, Any] = first_student_page.json()[
                    "data"
                ]
                assert len(first_student_page_data["items"]) == 1
                assert first_student_page_data["total_count"] == 2
                assert first_student_page_data["next_cursor"] is not None
                second_student_page = await client.get(
                    "/v1/counselor-relations/students",
                    headers=counselor_one_headers,
                    params={
                        "text": "First",
                        "limit": 1,
                        "cursor": first_student_page_data["next_cursor"],
                    },
                )
                assert second_student_page.status_code == 200
                second_student_page_data: dict[str, Any] = second_student_page.json()[
                    "data"
                ]
                assert len(second_student_page_data["items"]) == 1
                assert second_student_page_data["total_count"] == 2
                assert second_student_page_data["next_cursor"] is None

                accepted_received_ids: set[str] = set()
                accepted_cursor: str | None = None
                while True:
                    accepted_params: dict[str, str | int] = {
                        "status": "accepted",
                        "text": "first",
                        "limit": 1,
                    }
                    if accepted_cursor is not None:
                        accepted_params["cursor"] = accepted_cursor
                    accepted_page = await client.get(
                        "/v1/counselor-relations/invitations/received",
                        headers=counselor_one_headers,
                        params=accepted_params,
                    )
                    assert accepted_page.status_code == 200
                    accepted_received_ids.update(
                        item["invitation_id"]
                        for item in accepted_page.json()["data"]["items"]
                    )
                    accepted_cursor = accepted_page.json()["data"]["next_cursor"]
                    if accepted_cursor is None:
                        break
                assert {reinvited_id, race_first_id} <= accepted_received_ids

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
