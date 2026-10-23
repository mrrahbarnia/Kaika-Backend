from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    NotificationCampaignChannelModel,
    NotificationCampaignModel,
    NotificationMessageModel,
    NotificationReadReceiptModel,
)


@dataclass(frozen=True, kw_only=True)
class MessageRecord:
    id: domain.NotificationId
    kind: domain.NotificationKind
    origin: domain.NotificationOrigin
    metadata: domain.NotificationMetadata
    action_status: domain.NotificationActionStatus | None
    action_entity_id: UUID | None
    published_at: datetime
    read_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class FinalizedActionRecord:
    id: domain.NotificationId
    recipient_id: domain.RecipientId


@dataclass(frozen=True, kw_only=True)
class CampaignRecord:
    id: domain.CampaignId
    title: str
    body: str
    audience_kind: domain.AudienceKind
    channels: frozenset[domain.NotificationChannel]
    status: domain.CampaignStatus
    snapshot_at: datetime
    recipient_cursor: UUID | None
    processed_sms_count: int
    attempt_count: int
    created_at: datetime
    completed_at: datetime | None
    last_error: str | None
    claimed_at: datetime


class NotificationRepository:
    async def add_automated(
        self, session: AsyncSession, message: domain.NotificationMessage
    ) -> bool:
        """
        INSERT INTO notification_messages (id, kind, origin, recipient_id, source_event_id, title, body, metadata, published_at, action_status, action_entity_id)
        VALUES (:id, :kind, :origin, :recipient_id, :source_event_id, :title, :body, :metadata, :published_at, :action_status, :action_entity_id)
        ON CONFLICT (source_event_id, recipient_id) DO NOTHING
        RETURNING notification_messages.id;
        """
        inserted = await session.scalar(
            pg_insert(NotificationMessageModel)
            .values(
                {
                    NotificationMessageModel.id: message.notification_id,
                    NotificationMessageModel.kind: message.kind.value,
                    NotificationMessageModel.origin: message.origin,
                    NotificationMessageModel.recipient_id: message.recipient_id,
                    NotificationMessageModel.source_event_id: message.source_event_id,
                    NotificationMessageModel.title: message.title,
                    NotificationMessageModel.body: message.body,
                    NotificationMessageModel.metadata_: message.metadata,
                    NotificationMessageModel.published_at: message.published_at,
                    NotificationMessageModel.action_status: (
                        message.action_status.value
                        if message.action_status is not None
                        else None
                    ),
                    NotificationMessageModel.action_entity_id: message.action_entity_id,
                }
            )
            .on_conflict_do_nothing(
                index_elements=[
                    NotificationMessageModel.source_event_id,
                    NotificationMessageModel.recipient_id,
                ]
            )
            .returning(NotificationMessageModel.id)
        )
        return inserted is not None

    async def add_campaign(
        self,
        session: AsyncSession,
        *,
        message: domain.NotificationMessage,
        campaign: domain.NotificationCampaign,
    ) -> None:
        """
        INSERT INTO notification_messages (id, kind, origin, recipient_id, source_event_id, title, body, metadata, published_at, action_status, action_entity_id)
        VALUES (:id, :kind, 'ADMIN', NULL, NULL, :title, :body, :metadata, :published_at, :action_status, :action_entity_id);

        INSERT INTO notification_campaigns (id, audience_kind, status, snapshot_at, recipient_cursor, processed_sms_count, attempt_count, next_attempt_at, completed_at, last_error, last_error_at, updated_at)
        VALUES (:id, :audience_kind, :status, :snapshot_at, NULL, 0, 0, :now, :completed_at, NULL, NULL, :now);

        INSERT INTO notification_campaign_channels (campaign_id, channel)
        VALUES (:campaign_id, :channel), ...;
        """
        await session.execute(
            sa.insert(NotificationMessageModel).values(
                {
                    NotificationMessageModel.id: message.notification_id,
                    NotificationMessageModel.kind: message.kind.value,
                    NotificationMessageModel.origin: message.origin,
                    NotificationMessageModel.recipient_id: None,
                    NotificationMessageModel.source_event_id: None,
                    NotificationMessageModel.title: message.title,
                    NotificationMessageModel.body: message.body,
                    NotificationMessageModel.metadata_: message.metadata,
                    NotificationMessageModel.published_at: message.published_at,
                    NotificationMessageModel.action_status: (
                        message.action_status.value
                        if message.action_status is not None
                        else None
                    ),
                    NotificationMessageModel.action_entity_id: message.action_entity_id,
                }
            )
        )
        now = campaign.snapshot_at
        completed_at = (
            now if campaign.status is domain.CampaignStatus.COMPLETED else None
        )
        await session.execute(
            sa.insert(NotificationCampaignModel).values(
                {
                    NotificationCampaignModel.id: campaign.campaign_id,
                    NotificationCampaignModel.audience_kind: campaign.audience_kind,
                    NotificationCampaignModel.status: campaign.status,
                    NotificationCampaignModel.snapshot_at: campaign.snapshot_at,
                    NotificationCampaignModel.recipient_cursor: None,
                    NotificationCampaignModel.processed_sms_count: 0,
                    NotificationCampaignModel.attempt_count: 0,
                    NotificationCampaignModel.next_attempt_at: now,
                    NotificationCampaignModel.completed_at: completed_at,
                    NotificationCampaignModel.last_error: None,
                    NotificationCampaignModel.last_error_at: None,
                    NotificationCampaignModel.updated_at: now,
                }
            )
        )
        await session.execute(
            sa.insert(NotificationCampaignChannelModel).values(
                [
                    {
                        NotificationCampaignChannelModel.campaign_id: campaign.campaign_id,
                        NotificationCampaignChannelModel.channel: channel,
                    }
                    for channel in campaign.channels
                ]
            )
        )

    async def list_visible(
        self,
        session: AsyncSession,
        *,
        recipient_id: domain.RecipientId,
        activated_at: datetime,
        cursor: tuple[datetime, domain.NotificationId] | None,
        limit: int,
        unread_only: bool = False,
    ) -> list[MessageRecord]:
        """
        SELECT notification_messages.*, notification_read_receipts.read_at
        FROM notification_messages
        LEFT OUTER JOIN notification_read_receipts
            ON notification_read_receipts.notification_id = notification_messages.id
            AND notification_read_receipts.recipient_id = :recipient_id
        WHERE (
            notification_messages.recipient_id = :recipient_id
            OR (
                notification_messages.origin = 'ADMIN'
                AND EXISTS (
                    SELECT 1 FROM notification_campaigns
                    WHERE notification_campaigns.id = notification_messages.id
                      AND notification_campaigns.snapshot_at >= :activated_at
                      AND EXISTS (
                          SELECT 1 FROM notification_campaign_channels
                          WHERE notification_campaign_channels.campaign_id = notification_campaigns.id
                            AND notification_campaign_channels.channel = 'SYSTEM'
                      )
                )
            )
        )
        [AND notification_read_receipts.notification_id IS NULL]
        [AND (notification_messages.published_at, notification_messages.id) < (:cursor_published_at, :cursor_id)]
        ORDER BY notification_messages.published_at DESC, notification_messages.id DESC
        LIMIT :limit;
        """
        statement = self._visible_statement(
            recipient_id=recipient_id, activated_at=activated_at
        )
        if unread_only:
            statement = statement.where(
                NotificationReadReceiptModel.notification_id.is_(None)
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(
                    NotificationMessageModel.published_at,
                    NotificationMessageModel.id,
                )
                < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        NotificationMessageModel.published_at.desc(),
                        NotificationMessageModel.id.desc(),
                    ).limit(limit)
                )
            )
            .tuples()
            .all()
        )

        return [self._message_record(message, read_at) for message, read_at in rows]

    async def count_visible_unread(
        self,
        session: AsyncSession,
        *,
        recipient_id: domain.RecipientId,
        activated_at: datetime,
    ) -> int:
        """
        SELECT COUNT(notification_messages.id)
        FROM notification_messages
        LEFT OUTER JOIN notification_read_receipts
            ON notification_read_receipts.notification_id = notification_messages.id
            AND notification_read_receipts.recipient_id = :recipient_id
        WHERE (
            notification_messages.recipient_id = :recipient_id
            OR (
                notification_messages.origin = 'ADMIN'
                AND EXISTS (
                    SELECT 1 FROM notification_campaigns
                    WHERE notification_campaigns.id = notification_messages.id
                      AND notification_campaigns.snapshot_at >= :activated_at
                      AND EXISTS (
                          SELECT 1 FROM notification_campaign_channels
                          WHERE notification_campaign_channels.campaign_id = notification_campaigns.id
                            AND notification_campaign_channels.channel = 'SYSTEM'
                      )
                )
            )
        )
        AND notification_read_receipts.notification_id IS NULL;
        """
        statement = (
            self._visible_statement(
                recipient_id=recipient_id,
                activated_at=activated_at,
            )
            .where(NotificationReadReceiptModel.notification_id.is_(None))
            .with_only_columns(sa.func.count(NotificationMessageModel.id))
        )
        return int(await session.scalar(statement) or 0)

    async def get_visible(
        self,
        session: AsyncSession,
        *,
        notification_id: domain.NotificationId,
        recipient_id: domain.RecipientId,
        activated_at: datetime,
    ) -> MessageRecord | None:
        """
        SELECT notification_messages.*, notification_read_receipts.read_at
        FROM notification_messages
        LEFT OUTER JOIN notification_read_receipts
            ON notification_read_receipts.notification_id = notification_messages.id
            AND notification_read_receipts.recipient_id = :recipient_id
        WHERE (
            notification_messages.recipient_id = :recipient_id
            OR (
                notification_messages.origin = 'ADMIN'
                AND EXISTS (
                    SELECT 1 FROM notification_campaigns
                    WHERE notification_campaigns.id = notification_messages.id
                      AND notification_campaigns.snapshot_at >= :activated_at
                      AND EXISTS (
                          SELECT 1 FROM notification_campaign_channels
                          WHERE notification_campaign_channels.campaign_id = notification_campaigns.id
                            AND notification_campaign_channels.channel = 'SYSTEM'
                      )
                )
            )
        )
        AND notification_messages.id = :notification_id
        LIMIT 1;
        """
        row = (
            (
                await session.execute(
                    self._visible_statement(
                        recipient_id=recipient_id, activated_at=activated_at
                    )
                    .where(NotificationMessageModel.id == notification_id)
                    .limit(1)
                )
            )
            .tuples()
            .one_or_none()
        )
        return self._message_record(*row) if row is not None else None

    async def mark_read(
        self,
        session: AsyncSession,
        *,
        notification_id: domain.NotificationId,
        recipient_id: domain.RecipientId,
        read_at: datetime,
    ) -> None:
        """
        INSERT INTO notification_read_receipts (notification_id, recipient_id, read_at)
        VALUES (:notification_id, :recipient_id, :read_at)
        ON CONFLICT DO NOTHING;
        """
        await session.execute(
            pg_insert(NotificationReadReceiptModel)
            .values(
                {
                    NotificationReadReceiptModel.notification_id: notification_id,
                    NotificationReadReceiptModel.recipient_id: recipient_id,
                    NotificationReadReceiptModel.read_at: read_at,
                }
            )
            .on_conflict_do_nothing()
        )

    async def finalize_actionable_notification(
        self,
        session: AsyncSession,
        *,
        kind: domain.NotificationKind,
        action_entity_id: UUID,
        status: domain.NotificationActionStatus,
    ) -> FinalizedActionRecord | None:
        """
        UPDATE notification_messages
        SET action_status = :status
        WHERE notification_messages.kind = :kind
          AND notification_messages.action_entity_id = :action_entity_id
          AND notification_messages.action_status IN ('PENDING', :status)
        RETURNING notification_messages.id, notification_messages.recipient_id;
        """
        row = (
            (
                await session.execute(
                    sa.update(NotificationMessageModel)
                    .where(
                        NotificationMessageModel.kind == kind.value,
                        NotificationMessageModel.action_entity_id == action_entity_id,
                        NotificationMessageModel.action_status.in_(
                            (
                                domain.NotificationActionStatus.PENDING.value,
                                status.value,
                            )
                        ),
                    )
                    .values({NotificationMessageModel.action_status: status.value})
                    .returning(
                        NotificationMessageModel.id,
                        NotificationMessageModel.recipient_id,
                    )
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None

        if row[1] is None:
            return None

        return FinalizedActionRecord(
            id=domain.NotificationId(row[0]),
            recipient_id=domain.RecipientId(row[1]),
        )

    async def mark_all_read(
        self,
        session: AsyncSession,
        *,
        recipient_id: domain.RecipientId,
        activated_at: datetime,
        read_at: datetime,
    ) -> None:
        """
        INSERT INTO notification_read_receipts (notification_id, recipient_id, read_at)
        SELECT notification_messages.id, :recipient_id, :read_at
        FROM notification_messages
        WHERE (
            notification_messages.recipient_id = :recipient_id
            OR (
                notification_messages.origin = 'ADMIN'
                AND EXISTS (
                    SELECT 1 FROM notification_campaigns
                    WHERE notification_campaigns.id = notification_messages.id
                      AND notification_campaigns.snapshot_at >= :activated_at
                      AND EXISTS (
                          SELECT 1 FROM notification_campaign_channels
                          WHERE notification_campaign_channels.campaign_id = notification_campaigns.id
                            AND notification_campaign_channels.channel = 'SYSTEM'
                      )
                )
            )
        )
        AND NOT EXISTS (
            SELECT 1 FROM notification_read_receipts
            WHERE notification_read_receipts.notification_id = notification_messages.id
              AND notification_read_receipts.recipient_id = :recipient_id
        )
        ON CONFLICT DO NOTHING;
        """
        system_channel = sa.exists().where(
            NotificationCampaignChannelModel.campaign_id
            == NotificationCampaignModel.id,
            NotificationCampaignChannelModel.channel
            == domain.NotificationChannel.SYSTEM,
        )
        system_campaign = sa.exists().where(
            NotificationCampaignModel.id == NotificationMessageModel.id,
            NotificationCampaignModel.snapshot_at >= activated_at,
            system_channel,
        )
        visible_unread = sa.and_(
            sa.or_(
                NotificationMessageModel.recipient_id == recipient_id,
                sa.and_(
                    NotificationMessageModel.origin == domain.NotificationOrigin.ADMIN,
                    system_campaign,
                ),
            ),
            ~sa.exists().where(
                NotificationReadReceiptModel.notification_id
                == NotificationMessageModel.id,
                NotificationReadReceiptModel.recipient_id == recipient_id,
            ),
        )
        statement = pg_insert(NotificationReadReceiptModel).from_select(
            [
                NotificationReadReceiptModel.notification_id,
                NotificationReadReceiptModel.recipient_id,
                NotificationReadReceiptModel.read_at,
            ],
            sa.select(
                NotificationMessageModel.id,
                sa.literal(recipient_id),
                sa.literal(read_at),
            ).where(visible_unread),
        )
        await session.execute(statement.on_conflict_do_nothing())

    async def get_campaign(
        self, session: AsyncSession, campaign_id: domain.CampaignId
    ) -> CampaignRecord | None:
        """
        SELECT notification_campaigns.*, notification_messages.*
        FROM notification_campaigns
        JOIN notification_messages ON notification_messages.id = notification_campaigns.id
        WHERE notification_campaigns.id = :campaign_id
        LIMIT 1;

        SELECT channel FROM notification_campaign_channels WHERE campaign_id = :campaign_id;
        """
        row = (
            (
                await session.execute(
                    sa.select(NotificationCampaignModel, NotificationMessageModel)
                    .join(
                        NotificationMessageModel,
                        NotificationMessageModel.id == NotificationCampaignModel.id,
                    )
                    .where(NotificationCampaignModel.id == campaign_id)
                    .limit(1)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        campaign, message = row
        channels = await self._campaign_channels(session, campaign.id)
        return self._campaign_record(campaign, message, channels)

    async def claim_campaign(
        self,
        session: AsyncSession,
        *,
        now: datetime,
        stale_before: datetime,
    ) -> CampaignRecord | None:
        """
        UPDATE notification_campaigns
        SET status = 'PROCESSING',
            attempt_count = attempt_count + 1,
            updated_at = :now
        WHERE id IN (
            SELECT notification_campaigns.id
            FROM notification_campaigns
            WHERE EXISTS (
                SELECT 1 FROM notification_campaign_channels
                WHERE notification_campaign_channels.campaign_id = notification_campaigns.id
                  AND notification_campaign_channels.channel = 'SMS'
            )
            AND (
                (status IN ('PENDING', 'RETRY') AND next_attempt_at <= :now)
                OR (status = 'PROCESSING' AND updated_at <= :stale_before)
            )
            ORDER BY next_attempt_at, id
            LIMIT 1
            FOR UPDATE SKIP LOCKED
        )
        RETURNING notification_campaigns.*;

        SELECT * FROM notification_messages WHERE id = :claimed_id;
        SELECT channel FROM notification_campaign_channels WHERE campaign_id = :claimed_id;
        """
        ready = sa.and_(
            NotificationCampaignModel.status.in_(
                (domain.CampaignStatus.PENDING, domain.CampaignStatus.RETRY)
            ),
            NotificationCampaignModel.next_attempt_at <= now,
        )
        stale = sa.and_(
            NotificationCampaignModel.status == domain.CampaignStatus.PROCESSING,
            NotificationCampaignModel.updated_at <= stale_before,
        )
        sms_campaign = sa.exists().where(
            NotificationCampaignChannelModel.campaign_id
            == NotificationCampaignModel.id,
            NotificationCampaignChannelModel.channel == domain.NotificationChannel.SMS,
        )
        candidate = (
            sa.select(NotificationCampaignModel.id)
            .where(
                sms_campaign,
                sa.or_(ready, stale),
            )
            .order_by(
                NotificationCampaignModel.next_attempt_at, NotificationCampaignModel.id
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        claimed = (
            await session.scalars(
                sa.update(NotificationCampaignModel)
                .where(NotificationCampaignModel.id.in_(candidate))
                .values(
                    {
                        NotificationCampaignModel.status: domain.CampaignStatus.PROCESSING,
                        NotificationCampaignModel.attempt_count: NotificationCampaignModel.attempt_count
                        + 1,
                        NotificationCampaignModel.updated_at: now,
                    }
                )
                .returning(NotificationCampaignModel)
            )
        ).one_or_none()
        if claimed is None:
            return None
        message = await session.scalar(
            sa.select(NotificationMessageModel).where(
                NotificationMessageModel.id == claimed.id
            )
        )
        if message is None:
            return None
        channels = await self._campaign_channels(session, claimed.id)
        return self._campaign_record(claimed, message, channels)

    async def advance_campaign(
        self,
        session: AsyncSession,
        *,
        campaign_id: domain.CampaignId,
        claimed_at: datetime,
        recipient_cursor: UUID | None,
        processed_count: int,
        completed: bool,
        now: datetime,
    ) -> bool:
        """
        UPDATE notification_campaigns
        SET status = CASE WHEN :completed THEN 'COMPLETED' ELSE 'PENDING' END,
            recipient_cursor = :recipient_cursor,
            processed_sms_count = processed_sms_count + :processed_count,
            attempt_count = 0,
            next_attempt_at = :now,
            completed_at = CASE WHEN :completed THEN :now ELSE NULL END,
            last_error = NULL,
            last_error_at = NULL,
            updated_at = :now
        WHERE id = :campaign_id
          AND status = 'PROCESSING'
          AND updated_at = :claimed_at
        RETURNING id;
        """
        updated_id = await session.scalar(
            sa.update(NotificationCampaignModel)
            .where(
                NotificationCampaignModel.id == campaign_id,
                NotificationCampaignModel.status == domain.CampaignStatus.PROCESSING,
                NotificationCampaignModel.updated_at == claimed_at,
            )
            .values(
                {
                    NotificationCampaignModel.status: (
                        domain.CampaignStatus.COMPLETED
                        if completed
                        else domain.CampaignStatus.PENDING
                    ),
                    NotificationCampaignModel.recipient_cursor: recipient_cursor,
                    NotificationCampaignModel.processed_sms_count: NotificationCampaignModel.processed_sms_count
                    + processed_count,
                    NotificationCampaignModel.attempt_count: 0,
                    NotificationCampaignModel.next_attempt_at: now,
                    NotificationCampaignModel.completed_at: now if completed else None,
                    NotificationCampaignModel.last_error: None,
                    NotificationCampaignModel.last_error_at: None,
                    NotificationCampaignModel.updated_at: now,
                }
            )
            .returning(NotificationCampaignModel.id)
        )
        return updated_id is not None

    async def fail_campaign_attempt(
        self,
        session: AsyncSession,
        *,
        campaign_id: domain.CampaignId,
        claimed_at: datetime,
        attempt_count: int,
        max_attempts: int,
        next_attempt_at: datetime,
        error: str,
        now: datetime,
    ) -> bool:
        """
        UPDATE notification_campaigns
        SET status = CASE WHEN :terminal THEN 'FAILED' ELSE 'RETRY' END,
            next_attempt_at = :next_attempt_at,
            last_error = :error,
            last_error_at = :now,
            updated_at = :now
        WHERE id = :campaign_id
          AND status = 'PROCESSING'
          AND updated_at = :claimed_at
        RETURNING id;
        """
        terminal = attempt_count >= max_attempts
        updated_id = await session.scalar(
            sa.update(NotificationCampaignModel)
            .where(
                NotificationCampaignModel.id == campaign_id,
                NotificationCampaignModel.status == domain.CampaignStatus.PROCESSING,
                NotificationCampaignModel.updated_at == claimed_at,
            )
            .values(
                {
                    NotificationCampaignModel.status: (
                        domain.CampaignStatus.FAILED
                        if terminal
                        else domain.CampaignStatus.RETRY
                    ),
                    NotificationCampaignModel.next_attempt_at: next_attempt_at,
                    NotificationCampaignModel.last_error: error[-4000:],
                    NotificationCampaignModel.last_error_at: now,
                    NotificationCampaignModel.updated_at: now,
                }
            )
            .returning(NotificationCampaignModel.id)
        )
        return updated_id is not None

    @staticmethod
    def _message_record(
        message: NotificationMessageModel, read_at: datetime | None
    ) -> MessageRecord:
        metadata: domain.NotificationMetadata = {
            key: value
            for key, value in message.metadata_.items()
            if isinstance(value, (str, int))
        }
        return MessageRecord(
            id=message.id,
            kind=domain.NotificationKind(message.kind),
            origin=message.origin,
            metadata=metadata,
            action_status=(
                domain.NotificationActionStatus(message.action_status)
                if message.action_status is not None
                else None
            ),
            action_entity_id=message.action_entity_id,
            published_at=message.published_at,
            read_at=read_at,
        )

    @staticmethod
    def _campaign_record(
        campaign: NotificationCampaignModel,
        message: NotificationMessageModel,
        channels: frozenset[domain.NotificationChannel],
    ) -> CampaignRecord:
        if message.title is None or message.body is None:
            raise ValueError("campaign message content is required")
        return CampaignRecord(
            id=campaign.id,
            title=message.title,
            body=message.body,
            audience_kind=campaign.audience_kind,
            channels=channels,
            status=campaign.status,
            snapshot_at=campaign.snapshot_at,
            recipient_cursor=campaign.recipient_cursor,
            processed_sms_count=campaign.processed_sms_count,
            attempt_count=campaign.attempt_count,
            created_at=message.published_at,
            completed_at=campaign.completed_at,
            last_error=campaign.last_error,
            claimed_at=campaign.updated_at,
        )

    @staticmethod
    def _visible_statement(
        *, recipient_id: domain.RecipientId, activated_at: datetime
    ) -> sa.Select[tuple[NotificationMessageModel, datetime]]:
        """
        SELECT notification_messages.*, notification_read_receipts.read_at
        FROM notification_messages
        LEFT OUTER JOIN notification_read_receipts
            ON notification_read_receipts.notification_id = notification_messages.id
            AND notification_read_receipts.recipient_id = :recipient_id
        WHERE (
            notification_messages.recipient_id = :recipient_id
            OR (
                notification_messages.origin = 'ADMIN'
                AND EXISTS (
                    SELECT 1 FROM notification_campaigns
                    WHERE notification_campaigns.id = notification_messages.id
                      AND notification_campaigns.snapshot_at >= :activated_at
                      AND EXISTS (
                          SELECT 1 FROM notification_campaign_channels
                          WHERE notification_campaign_channels.campaign_id = notification_campaigns.id
                            AND notification_campaign_channels.channel = 'SYSTEM'
                      )
                )
            )
        );
        """
        system_channel = sa.exists().where(
            NotificationCampaignChannelModel.campaign_id
            == NotificationCampaignModel.id,
            NotificationCampaignChannelModel.channel
            == domain.NotificationChannel.SYSTEM,
        )
        system_campaign = sa.exists().where(
            NotificationCampaignModel.id == NotificationMessageModel.id,
            NotificationCampaignModel.snapshot_at >= activated_at,
            system_channel,
        )
        return (
            sa.select(NotificationMessageModel, NotificationReadReceiptModel.read_at)
            .outerjoin(
                NotificationReadReceiptModel,
                sa.and_(
                    NotificationReadReceiptModel.notification_id
                    == NotificationMessageModel.id,
                    NotificationReadReceiptModel.recipient_id == recipient_id,
                ),
            )
            .where(
                sa.or_(
                    NotificationMessageModel.recipient_id == recipient_id,
                    sa.and_(
                        NotificationMessageModel.origin
                        == domain.NotificationOrigin.ADMIN,
                        system_campaign,
                    ),
                )
            )
        )

    @staticmethod
    async def _campaign_channels(
        session: AsyncSession, campaign_id: domain.CampaignId
    ) -> frozenset[domain.NotificationChannel]:
        """
        SELECT notification_campaign_channels.channel
        FROM notification_campaign_channels
        WHERE notification_campaign_channels.campaign_id = :campaign_id;
        """
        channels = await session.scalars(
            sa.select(NotificationCampaignChannelModel.channel).where(
                NotificationCampaignChannelModel.campaign_id == campaign_id
            )
        )
        return frozenset(channels.all())
