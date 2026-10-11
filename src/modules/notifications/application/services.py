from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.identity.application import NotificationRecipientDirectory

from .. import domain
from ..infra import NotificationRepository
from . import errors
from .models import NotificationView


def _now() -> datetime:
    return datetime.now(UTC)


# def _campaign_view(record: object) -> CampaignView:
#     from ..infra import CampaignRecord

#     if not isinstance(record, CampaignRecord):
#         raise TypeError("invalid campaign record")
#     return CampaignView(
#         campaign_id=record.id,
#         title=record.title,
#         body=record.body,
#         channels=record.channels,
#         audience_kind=record.audience_kind,
#         status=record.status,
#         snapshot_at=record.snapshot_at,
#         processed_sms_count=record.processed_sms_count,
#         created_at=record.created_at,
#         completed_at=record.completed_at,
#         last_error=record.last_error,
#     )


class NotificationService:
    def __init__(
        self,
        *,
        repo: NotificationRepository,
        recipient_directory: NotificationRecipientDirectory,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._recipient_directory = recipient_directory
        self._session_maker = session_maker

    # async def create_campaign(
    #     self, command: CreateCampaignCommand
    # ) -> CampaignView:
    #     now = _now()
    #     campaign_id = domain.CampaignId(uuid7())
    #     message = domain.NotificationMessage(
    #         notification_id=domain.NotificationId(campaign_id),
    #         kind=domain.NotificationKind.ADMIN_BROADCAST,
    #         origin=domain.NotificationOrigin.ADMIN,
    #         recipient_id=None,
    #         source_event_id=None,
    #         title=command.title,
    #         body=command.body,
    #         metadata={"audience": command.audience.kind.value},
    #         published_at=now,
    #     )
    #     status = (
    #         domain.CampaignStatus.PENDING
    #         if domain.NotificationChannel.SMS in command.channels
    #         else domain.CampaignStatus.COMPLETED
    #     )
    #     campaign = domain.NotificationCampaign(
    #         campaign_id=campaign_id,
    #         channels=command.channels,
    #         audience_kind=command.audience.kind,
    #         snapshot_at=now,
    #         status=status,
    #     )
    #     async with self._session_maker.begin() as session:
    #         await self._repo.add_campaign(
    #             session, message=message, campaign=campaign
    #         )
    #         record = await self._repo.get_campaign(session, campaign_id)
    #     if record is None:
    #         raise errors.CampaignNotFound()
    #     return _campaign_view(record)

    # async def get_campaign(self, campaign_id: domain.CampaignId) -> CampaignView:
    #     async with self._session_maker() as session:
    #         record = await self._repo.get_campaign(session, campaign_id)
    #     if record is None:
    #         raise errors.CampaignNotFound()
    #     return _campaign_view(record)

    async def mark_read(
        self,
        *,
        recipient_id: domain.RecipientId,
        notification_id: domain.NotificationId,
    ) -> NotificationView:
        read_at = _now()
        async with self._session_maker.begin() as session:
            recipient = await self._recipient_directory.get_active_recipient(
                session, UUID(str(recipient_id))
            )
            if recipient is None:
                raise errors.NotificationNotFound()
            record = await self._repo.get_visible(
                session,
                notification_id=notification_id,
                recipient_id=recipient_id,
                activated_at=recipient.activated_at,
            )
            if record is None:
                raise errors.NotificationNotFound()
            await self._repo.mark_read(
                session,
                notification_id=notification_id,
                recipient_id=recipient_id,
                read_at=read_at,
            )
        return NotificationView(
            notification_id=record.id,
            kind=record.kind,
            origin=record.origin,
            metadata=record.metadata,
            action_status=record.action_status,
            action_entity_id=record.action_entity_id,
            published_at=record.published_at,
            is_read=True,
            read_at=record.read_at or read_at,
        )

    async def mark_all_read(self, *, recipient_id: domain.RecipientId) -> None:
        read_at = _now()
        async with self._session_maker.begin() as session:
            recipient = await self._recipient_directory.get_active_recipient(
                session, UUID(str(recipient_id))
            )
            if recipient is None:
                raise errors.NotificationNotFound()
            await self._repo.mark_all_read(
                session,
                recipient_id=recipient_id,
                activated_at=recipient.activated_at,
                read_at=read_at,
            )


class AutomatedNotificationService:
    def __init__(self, *, repo: NotificationRepository) -> None:
        self._repo = repo

    async def create(
        self,
        session: AsyncSession,
        *,
        source_event_id: UUID,
        recipient_id: domain.RecipientId,
        kind: domain.NotificationKind,
        metadata: domain.NotificationMetadata,
        published_at: datetime,
        action_entity_id: UUID | None = None,
    ) -> bool:
        action_status = (
            domain.NotificationActionStatus.PENDING
            if action_entity_id is not None
            else None
        )
        message = domain.NotificationMessage(
            notification_id=domain.NotificationId(uuid7()),
            kind=kind,
            origin=domain.NotificationOrigin.AUTOMATED,
            recipient_id=recipient_id,
            source_event_id=source_event_id,
            title=None,
            body=None,
            metadata=metadata,
            published_at=published_at,
            action_status=action_status,
            action_entity_id=action_entity_id,
        )
        return await self._repo.add_automated(session, message)

    async def finalize_actionable_notification(
        self,
        session: AsyncSession,
        *,
        kind: domain.NotificationKind,
        action_entity_id: UUID,
        status: domain.NotificationActionStatus,
        read_at: datetime,
    ) -> None:
        """Finalize and read the notification projection, not its source entity."""
        finalized = await self._repo.finalize_actionable_notification(
            session,
            kind=kind,
            action_entity_id=action_entity_id,
            status=status,
        )
        if finalized is None:
            raise errors.ActionableNotificationNotFound()

        await self._repo.mark_read(
            session,
            notification_id=finalized.id,
            recipient_id=finalized.recipient_id,
            read_at=read_at,
        )
