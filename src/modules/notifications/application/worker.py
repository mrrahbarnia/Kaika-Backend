from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.application import NotificationRecipientDirectory

from ..infra import NotificationRepository
from .interfaces import SmsSender


class CampaignProcessor:
    def __init__(
        self,
        *,
        repo: NotificationRepository,
        recipient_directory: NotificationRecipientDirectory,
        sms_sender: SmsSender,
        session_maker: async_sessionmaker[AsyncSession],
        batch_size: int,
        lease_seconds: float,
        max_attempts: int,
        base_delay_seconds: float,
        max_delay_seconds: float,
    ) -> None:
        self._repo = repo
        self._recipient_directory = recipient_directory
        self._sms_sender = sms_sender
        self._session_maker = session_maker
        self._batch_size = batch_size
        self._lease_seconds = lease_seconds
        self._max_attempts = max_attempts
        self._base_delay_seconds = base_delay_seconds
        self._max_delay_seconds = max_delay_seconds

    async def process_one(self) -> bool:
        now = datetime.now(UTC)
        async with self._session_maker.begin() as session:
            campaign = await self._repo.claim_campaign(
                session,
                now=now,
                stale_before=now - timedelta(seconds=self._lease_seconds),
            )
        if campaign is None:
            return False

        try:
            async with self._session_maker() as session:
                recipients = await self._recipient_directory.list_active_recipients(
                    session,
                    activated_on_or_before=campaign.snapshot_at,
                    cursor=campaign.recipient_cursor,
                    limit=self._batch_size,
                )
            for recipient in recipients:
                await self._sms_sender.send(
                    phone_number=recipient.phone_number,
                    title=campaign.title,
                    body=campaign.body,
                    idempotency_key=f"{campaign.id}:{recipient.user_id}",
                )
            finished_at = datetime.now(UTC)
            cursor = (
                UUID(str(recipients[-1].user_id))
                if recipients
                else campaign.recipient_cursor
            )
            async with self._session_maker.begin() as session:
                await self._repo.advance_campaign(
                    session,
                    campaign_id=campaign.id,
                    claimed_at=campaign.claimed_at,
                    recipient_cursor=cursor,
                    processed_count=len(recipients),
                    completed=len(recipients) < self._batch_size,
                    now=finished_at,
                )
        except Exception as error:
            failed_at = datetime.now(UTC)
            delay = min(
                self._base_delay_seconds * (2 ** (campaign.attempt_count - 1)),
                self._max_delay_seconds,
            )
            async with self._session_maker.begin() as session:
                await self._repo.fail_campaign_attempt(
                    session,
                    campaign_id=campaign.id,
                    claimed_at=campaign.claimed_at,
                    attempt_count=campaign.attempt_count,
                    max_attempts=self._max_attempts,
                    next_attempt_at=failed_at + timedelta(seconds=delay),
                    error=f"{type(error).__name__}: {error}",
                    now=failed_at,
                )
        return True
