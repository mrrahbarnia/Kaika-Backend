from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .. import domain


@dataclass(frozen=True, kw_only=True)
class AudienceSelector:
    kind: domain.AudienceKind


@dataclass(frozen=True, kw_only=True)
class CreateCampaignCommand:
    title: str
    body: str
    channels: frozenset[domain.NotificationChannel]
    audience: AudienceSelector


@dataclass(frozen=True, kw_only=True)
class NotificationView:
    notification_id: domain.NotificationId
    kind: domain.NotificationKind
    origin: domain.NotificationOrigin
    metadata: domain.NotificationMetadata
    action_status: domain.NotificationActionStatus | None
    action_entity_id: UUID | None
    published_at: datetime
    is_read: bool
    read_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class NotificationPage:
    items: tuple[NotificationView, ...]
    unread_count: int
    next_cursor: str | None


@dataclass(frozen=True, kw_only=True)
class CampaignView:
    campaign_id: domain.CampaignId
    title: str
    body: str
    channels: frozenset[domain.NotificationChannel]
    audience_kind: domain.AudienceKind
    status: domain.CampaignStatus
    snapshot_at: datetime
    processed_sms_count: int
    created_at: datetime
    completed_at: datetime | None
    last_error: str | None
