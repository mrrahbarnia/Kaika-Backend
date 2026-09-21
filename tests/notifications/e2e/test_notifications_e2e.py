"""
Temporarily disabled while notification campaign logic is disabled.

import asyncio
from datetime import UTC, datetime, timedelta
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
from src.modules.events import EventHandlerContext
from src.modules.gamification import domain as gamification_domain
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_identity_session_maker,
)
from src.modules.identity.infra import (
    JWT,
    PostgresNotificationRecipientDirectory,
)
from src.modules.identity.infra.db_models import AccountModel, ProfileModel
from src.modules.notifications import application, domain
from src.modules.notifications.application.event_handlers import (
    notify_achievement_earned,
    notify_counselor_invitation_accepted,
    notify_counselor_invitation_received,
    notify_counselor_invitation_rejected,
    notify_frozen_days_refilled,
)
from src.modules.notifications.infra import NotificationRepository
from src.modules.notifications.infra.db_models import (
    NotificationMessageModel,
    NotificationReadReceiptModel,
)
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from .support import ContainerEndpoints


class RecordingSmsSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(
        self,
        *,
        phone_number: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> None:
        assert title and body
        self.sent.append((phone_number, idempotency_key))


class FailingSmsSender:
    async def send(
        self,
        *,
        phone_number: str,
        title: str,
        body: str,
        idempotency_key: str,
    ) -> None:
        raise RuntimeError("temporary SMS failure")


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
    command.downgrade(config, "7c91e4a62f30")
    command.upgrade(config, "head")
    command.check(config)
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


async def _seed_user(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID,
    phone_number: str,
    role: identity_domain.PlatformRole,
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
                    ProfileModel.last_name: "Recipient",
                    ProfileModel.invitation_code: str(user_id)
                    .replace("-", "")[:12]
                    .upper(),
                    ProfileModel.invited_by_user_id: None,
                }
            )
        )


@pytest.mark.e2e
def test_notifications_api_events_and_batched_sms(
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
        before = datetime.now(UTC) - timedelta(minutes=1)
        admin, student, counselor, late_user = uuid4(), uuid4(), uuid4(), uuid4()
        initial = (
            (admin, "+989120000001", identity_domain.PlatformRole.ADMIN),
            (student, "+989120000002", identity_domain.PlatformRole.USER),
            (counselor, "+989120000003", identity_domain.PlatformRole.COUNSELOR),
        )
        for user_id, phone, role in initial:
            await _seed_user(
                session_maker,
                user_id=user_id,
                phone_number=phone,
                role=role,
                activated_at=before,
            )

        admin_headers = _headers(admin, identity_domain.PlatformRole.ADMIN)
        student_headers = _headers(student, identity_domain.PlatformRole.USER)
        counselor_headers = _headers(counselor, identity_domain.PlatformRole.COUNSELOR)
        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                denied = await client.post(
                    "/v1/notifications/campaigns",
                    headers=student_headers,
                    json={
                        "title": "پیام",
                        "body": "متن",
                        "channels": ["system"],
                        "audience": {"kind": "all_active"},
                    },
                )
                assert denied.status_code == 403

                system = await client.post(
                    "/v1/notifications/campaigns",
                    headers=admin_headers,
                    json={
                        "title": "اطلاعیه عمومی",
                        "body": "متن اطلاعیه",
                        "channels": ["system"],
                        "audience": {"kind": "all_active"},
                    },
                )
                assert system.status_code == 202
                system_id = system.json()["data"]["campaign_id"]
                assert system.json()["data"]["status"] == "completed"

                sms = await client.post(
                    "/v1/notifications/campaigns",
                    headers=admin_headers,
                    json={
                        "title": "پیامک عمومی",
                        "body": "متن پیامک",
                        "channels": ["sms"],
                        "audience": {"kind": "all_active"},
                    },
                )
                assert sms.status_code == 202
                sms_id = sms.json()["data"]["campaign_id"]

                await _seed_user(
                    session_maker,
                    user_id=late_user,
                    phone_number="+989120000004",
                    role=identity_domain.PlatformRole.USER,
                    activated_at=datetime.now(UTC) + timedelta(days=1),
                )
                late_headers = _headers(late_user, identity_domain.PlatformRole.USER)

                first_page = await client.get(
                    "/v1/notifications?limit=1", headers=student_headers
                )
                assert first_page.status_code == 200
                assert [
                    item["notification_id"]
                    for item in first_page.json()["data"]["items"]
                ] == [system_id]
                assert (
                    await client.get("/v1/notifications", headers=counselor_headers)
                ).json()["data"]["items"][0]["notification_id"] == system_id
                assert (
                    await client.get("/v1/notifications", headers=late_headers)
                ).json()["data"]["items"] == []

                detail = await client.get(
                    f"/v1/notifications/{system_id}", headers=student_headers
                )
                assert detail.status_code == 200
                assert detail.json()["data"]["is_read"] is False
                for _ in range(2):
                    marked = await client.post(
                        f"/v1/notifications/{system_id}/read",
                        headers=student_headers,
                    )
                    assert marked.status_code == 200
                    assert marked.json()["data"]["is_read"] is True
                assert (
                    await client.get(
                        f"/v1/notifications/{sms_id}", headers=student_headers
                    )
                ).status_code == 404

                event = gamification_domain.AchievementEarned(
                    user_id=gamification_domain.UserId(student),
                    achievement_code=gamification_domain.AchievementCode.CONSISTENCY,
                    achievement_level=1,
                )
                context = EventHandlerContext(
                    session_maker=session_maker, redis_client=redis_client
                )
                await notify_achievement_earned(event, context)
                await notify_achievement_earned(event, context)
                frozen_event = gamification_domain.FrozenDaysRefilled(
                    user_id=gamification_domain.UserId(student), frozen_days=3
                )
                invitation_id = counselor_domain.InvitationId(uuid4())
                invited_event = counselor_domain.StudentInvitedByCounselor(
                    invitation_id=invitation_id,
                    counselor_id=counselor_domain.CounselorId(counselor),
                    student_id=counselor_domain.StudentId(student),
                )
                accepted_event = counselor_domain.CounselorInvitationAccepted(
                    invitation_id=invitation_id,
                    counselor_id=counselor_domain.CounselorId(counselor),
                    student_id=counselor_domain.StudentId(student),
                )
                rejected_event = counselor_domain.CounselorInvitationRejected(
                    invitation_id=counselor_domain.InvitationId(uuid4()),
                    counselor_id=counselor_domain.CounselorId(counselor),
                    student_id=counselor_domain.StudentId(student),
                )
                await notify_frozen_days_refilled(frozen_event, context)
                await notify_frozen_days_refilled(frozen_event, context)
                await notify_counselor_invitation_received(invited_event, context)
                await notify_counselor_invitation_received(invited_event, context)
                await notify_counselor_invitation_accepted(accepted_event, context)
                await notify_counselor_invitation_accepted(accepted_event, context)
                await notify_counselor_invitation_rejected(rejected_event, context)
                await notify_counselor_invitation_rejected(rejected_event, context)
                page = await client.get(
                    "/v1/notifications?limit=1", headers=student_headers
                )
                assert len(page.json()["data"]["items"]) == 1
                assert page.json()["data"]["next_cursor"] is not None

                schema = app.openapi()
                assert set(
                    schema["paths"]["/v1/notifications/campaigns"]["post"]["responses"]
                ) == {"202", "400", "401", "403", "422"}

            sender = RecordingSmsSender()
            processor = application.CampaignProcessor(
                repo=NotificationRepository(),
                recipient_directory=PostgresNotificationRecipientDirectory(),
                sms_sender=sender,
                session_maker=session_maker,
                batch_size=2,
                lease_seconds=30,
                max_attempts=3,
                base_delay_seconds=0.1,
                max_delay_seconds=1,
            )
            assert await processor.process_one() is True
            assert await processor.process_one() is True
            assert await processor.process_one() is False
            assert len(sender.sent) == 3
            assert all(key.startswith(f"{sms_id}:") for _, key in sender.sent)

            service = application.NotificationService(
                repo=NotificationRepository(),
                recipient_directory=PostgresNotificationRecipientDirectory(),
                session_maker=session_maker,
            )
            failed_campaign = await service.create_campaign(
                application.CreateCampaignCommand(
                    title="پیام ناموفق",
                    body="متن",
                    channels=frozenset({domain.NotificationChannel.SMS}),
                    audience=application.AudienceSelector(
                        kind=domain.AudienceKind.ALL_ACTIVE
                    ),
                )
            )
            failing_processor = application.CampaignProcessor(
                repo=NotificationRepository(),
                recipient_directory=PostgresNotificationRecipientDirectory(),
                sms_sender=FailingSmsSender(),
                session_maker=session_maker,
                batch_size=100,
                lease_seconds=30,
                max_attempts=1,
                base_delay_seconds=0.1,
                max_delay_seconds=1,
            )
            assert await failing_processor.process_one() is True
            failed_status = await service.get_campaign(failed_campaign.campaign_id)
            assert failed_status.status is domain.CampaignStatus.FAILED
            assert failed_status.last_error == "RuntimeError: temporary SMS failure"

            lease_campaign = await service.create_campaign(
                application.CreateCampaignCommand(
                    title="بازیابی اجاره",
                    body="متن",
                    channels=frozenset({domain.NotificationChannel.SMS}),
                    audience=application.AudienceSelector(
                        kind=domain.AudienceKind.ALL_ACTIVE
                    ),
                )
            )
            repo = NotificationRepository()
            claim_time = datetime.now(UTC)
            async with session_maker.begin() as session:
                claimed = await repo.claim_campaign(
                    session,
                    now=claim_time,
                    stale_before=claim_time - timedelta(seconds=30),
                )
                assert claimed is not None and claimed.id == lease_campaign.campaign_id
                await session.execute(
                    sa.text(
                        "UPDATE notification_campaigns "
                        "SET updated_at = :stale_at WHERE id = :campaign_id"
                    ),
                    {
                        "stale_at": claim_time - timedelta(minutes=1),
                        "campaign_id": lease_campaign.campaign_id,
                    },
                )
            recovery_sender = RecordingSmsSender()
            recovery_processor = application.CampaignProcessor(
                repo=repo,
                recipient_directory=PostgresNotificationRecipientDirectory(),
                sms_sender=recovery_sender,
                session_maker=session_maker,
                batch_size=100,
                lease_seconds=30,
                max_attempts=3,
                base_delay_seconds=0.1,
                max_delay_seconds=1,
            )
            assert await recovery_processor.process_one() is True
            recovered_status = await service.get_campaign(lease_campaign.campaign_id)
            assert recovered_status.status is domain.CampaignStatus.COMPLETED
            assert len(recovery_sender.sent) == 3

            async with session_maker() as session:
                message_count = await session.scalar(
                    sa.select(sa.func.count(NotificationMessageModel.id))
                )
                receipt_count = await session.scalar(
                    sa.select(
                        sa.func.count(NotificationReadReceiptModel.notification_id)
                    )
                )
                source_count = await session.scalar(
                    sa.select(sa.func.count(NotificationMessageModel.id)).where(
                        NotificationMessageModel.source_event_id.in_(
                            (
                                event.event_id,
                                frozen_event.event_id,
                                invited_event.event_id,
                                accepted_event.event_id,
                                rejected_event.event_id,
                            )
                        )
                    )
                )
                personal_plan = (
                    (
                        await session.execute(
                            sa.text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT id FROM notification_messages "
                                "WHERE recipient_id = :recipient_id "
                                "ORDER BY published_at DESC, id DESC LIMIT 20"
                            ),
                            {"recipient_id": student},
                        )
                    )
                    .scalars()
                    .all()
                )
                campaign_plan = (
                    (
                        await session.execute(
                            sa.text(
                                "EXPLAIN (ANALYZE, BUFFERS) "
                                "SELECT c.id FROM notification_campaigns c "
                                "JOIN notification_campaign_channels ch "
                                "ON ch.campaign_id = c.id "
                                "WHERE ch.channel = 'SYSTEM' "
                                "ORDER BY c.snapshot_at DESC, c.id DESC LIMIT 20"
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                assert message_count == 9
                assert receipt_count == 1
                assert source_count == 5
                assert any("Planning Time" in line for line in personal_plan)
                assert any("Planning Time" in line for line in campaign_plan)
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
"""
