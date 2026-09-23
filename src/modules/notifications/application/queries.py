import base64
import binascii
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.application import NotificationRecipientDirectory

from .. import domain
from ..infra import MessageRecord, NotificationRepository
from . import errors
from .models import NotificationPage, NotificationView


def _encode_cursor(timestamp: datetime, identifier: UUID) -> str:
    raw = f"{timestamp.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(value: str | None) -> tuple[datetime, UUID] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        timestamp_value, identifier_value = raw.split("|", maxsplit=1)
        timestamp = datetime.fromisoformat(timestamp_value)
        identifier = UUID(identifier_value)
    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid pagination cursor") from error
    offset = timestamp.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError("invalid pagination cursor")
    return timestamp, identifier


def _view(record: MessageRecord) -> NotificationView:
    return NotificationView(
        notification_id=record.id,
        kind=record.kind,
        origin=record.origin,
        metadata=record.metadata,
        action_status=record.action_status,
        action_entity_id=record.action_entity_id,
        published_at=record.published_at,
        is_read=record.read_at is not None,
        read_at=record.read_at,
    )


class NotificationQueryService:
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

    async def list_notifications(
        self,
        recipient_id: domain.RecipientId,
        *,
        cursor: str | None,
        limit: int,
        unread_only: bool = False,
    ) -> NotificationPage:
        decoded = _decode_cursor(cursor)
        typed_cursor = (
            (decoded[0], domain.NotificationId(decoded[1]))
            if decoded is not None
            else None
        )
        async with self._session_maker() as session:
            recipient = await self._recipient_directory.get_active_recipient(
                session, UUID(str(recipient_id))
            )
            if recipient is None:
                raise errors.NotificationNotFound()

            unread_count = await self._repo.count_visible_unread(
                session,
                recipient_id=recipient_id,
                activated_at=recipient.activated_at,
            )
            records = await self._repo.list_visible(
                session,
                recipient_id=recipient_id,
                activated_at=recipient.activated_at,
                cursor=typed_cursor,
                limit=limit + 1,
                unread_only=unread_only,
            )
        has_more = len(records) > limit
        visible = records[:limit]
        next_cursor = (
            _encode_cursor(visible[-1].published_at, visible[-1].id)
            if has_more
            else None
        )

        return NotificationPage(
            items=tuple(_view(record) for record in visible),
            unread_count=unread_count,
            next_cursor=next_cursor,
        )

    async def get_notification(
        self,
        recipient_id: domain.RecipientId,
        notification_id: domain.NotificationId,
    ) -> NotificationView:
        async with self._session_maker() as session:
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
        return _view(record)
