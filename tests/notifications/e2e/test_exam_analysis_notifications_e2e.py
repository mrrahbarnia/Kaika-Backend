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
from src.modules.counselor_relations.infra.db_models import StudentRelationModel
from src.modules.events import EventConsumer, OutboxWriter, RetryPolicy
from src.modules.events.application import DEFAULT_REGISTRY
from src.modules.events.entrypoint.worker import load_handler_modules
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.exam_analysis import domain as exam_domain
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_identity_session_maker,
)
from src.modules.identity.infra import JWT
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.notifications import domain as notification_domain
from src.modules.notifications.infra.db_models import NotificationMessageModel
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


def _headers(
    user_id: UUID,
    role: identity_domain.PlatformRole = identity_domain.PlatformRole.COUNSELOR,
) -> dict[str, str]:
    token = JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    ).create_access(
        TokenIdentity(
            user_id=identity_domain.UserId(user_id),
            role=role,
        )
    )
    return {"Authorization": f"Bearer {token}"}


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    phone_number: str,
    role: identity_domain.PlatformRole = identity_domain.PlatformRole.USER,
    activated_at: datetime,
) -> None:
    async with session_maker.begin() as session:
        await session.execute(
            sa.insert(AccountModel).values(
                {
                    AccountModel.id: identity_domain.UserId(user_id),
                    AccountModel.hashed_password: "unused-password-hash",
                    AccountModel.phone_number: phone_number,
                    AccountModel.role: role,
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
                    ProfileModel.last_name: "User",
                    ProfileModel.invitation_code: str(user_id)
                    .replace("-", "")[:12]
                    .upper(),
                    ProfileModel.invited_by_user_id: None,
                }
            )
        )


@pytest.mark.e2e
def test_exam_analysis_completed_notification_lifecycle(
    notifications_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(notifications_containers)

    async def scenario() -> None:
        redis_client = Redis.from_url(
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_identity_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client

        now = datetime.now(UTC)
        student_id = uuid4()
        counselor_id = uuid4()
        unassigned_student_id = uuid4()

        await _seed_user(
            session_maker,
            user_id=student_id,
            phone_number="+989120000031",
            role=identity_domain.PlatformRole.USER,
            activated_at=now,
        )
        await _seed_user(
            session_maker,
            user_id=counselor_id,
            phone_number="+989120000032",
            role=identity_domain.PlatformRole.COUNSELOR,
            activated_at=now,
        )
        await _seed_user(
            session_maker,
            user_id=unassigned_student_id,
            phone_number="+989120000033",
            role=identity_domain.PlatformRole.USER,
            activated_at=now,
        )

        # Seed counselor assignment for assigned student
        async with session_maker.begin() as session:
            await session.execute(
                sa.insert(StudentRelationModel).values(
                    {
                        StudentRelationModel.student_id: student_id,
                        StudentRelationModel.assigned_counselor_id: counselor_id,
                        StudentRelationModel.assigned_at: now,
                        StudentRelationModel.created_at: now,
                        StudentRelationModel.updated_at: now,
                    }
                )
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
                max_attempts=3,
                base_delay_seconds=0.01,
                backoff_multiplier=2,
                max_delay_seconds=0.1,
                jitter_ratio=0,
            ),
        )

        try:
            # Emit ExamAnalysisCompleted for assigned student
            exam_analysis_id_1 = exam_domain.ExamAnalysisId(uuid4())
            event_1 = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_analysis_id_1,
                student_id=exam_domain.UserId(student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(uuid4()),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="Test Exam",
                exam_date=datetime.now(UTC).date(),
            )
            outbox_writer = OutboxWriter(PostgresEventRepo())
            async with session_maker.begin() as session:
                await outbox_writer.write(
                    session=session,
                    events=[event_1],
                    schema_version=1,
                )

            # Emit ExamAnalysisCompleted for unassigned student
            exam_analysis_id_2 = exam_domain.ExamAnalysisId(uuid4())
            event_2 = exam_domain.ExamAnalysisCompleted(
                exam_analysis_id=exam_analysis_id_2,
                student_id=exam_domain.UserId(unassigned_student_id),
                scheduled_exam_id=exam_domain.ScheduledExamId(uuid4()),
                provider=exam_domain.ExamProvider.MAZE,
                curriculum_id=exam_domain.CurriculumId(uuid4()),
                exam_season_id=exam_domain.ExamSeasonId(uuid4()),
                exam_title="Test Exam",
                exam_date=datetime.now(UTC).date(),
            )
            async with session_maker.begin() as session:
                await outbox_writer.write(
                    session=session,
                    events=[event_2],
                    schema_version=1,
                )

            # Consume both events
            result = await consumer.run_once()
            assert result.completed_deliveries >= 2
            assert result.dead_lettered_events == 0
            assert result.dead_lettered_deliveries == 0

            # Verify notification was created for counselor
            async with session_maker() as session:
                notifications = (
                    await session.scalars(
                        sa.select(NotificationMessageModel).where(
                            NotificationMessageModel.recipient_id == counselor_id
                        )
                    )
                ).all()
                assert len(notifications) == 1
                notif = notifications[0]
                assert (
                    notif.kind
                    == notification_domain.NotificationKind.EXAM_ANALYSIS_COMPLETED.value
                )
                assert notif.action_status is None
                assert notif.action_entity_id is None
                assert notif.metadata_ == {
                    "exam_analysis_id": str(exam_analysis_id_1),
                    "student_id": str(student_id),
                }

                # Verify unassigned student produced no notifications
                unassigned_count = await session.scalar(
                    sa.select(sa.func.count(NotificationMessageModel.id)).where(
                        NotificationMessageModel.metadata_["student_id"].astext
                        == str(unassigned_student_id)
                    )
                )
                assert unassigned_count == 0

            # Verify counselor can list notifications via HTTP API
            counselor_headers = _headers(
                counselor_id, role=identity_domain.PlatformRole.COUNSELOR
            )
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                resp = await client.get("/v1/notifications", headers=counselor_headers)
                assert resp.status_code == 200
                body = resp.json()["data"]
                assert body["unread_count"] == 1
                items = body["items"]
                assert len(items) == 1
                item = items[0]
                assert item["kind"] == "exam_analysis_completed"
                assert item["metadata"] == {
                    "exam_analysis_id": str(exam_analysis_id_1),
                    "student_id": str(student_id),
                }
                assert item["action_status"] is None
                assert item["is_read"] is False

        finally:
            await redis_client.aclose()
            app.dependency_overrides.clear()

    asyncio.run(scenario())
