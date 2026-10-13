from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto
from uuid import UUID

from . import errors
from .types import CampaignId, NotificationId, RecipientId

type NotificationMetadataValue = str | int
type NotificationMetadata = dict[str, NotificationMetadataValue]


class NotificationChannel(StrEnum):
    SYSTEM = auto()
    SMS = auto()


class NotificationOrigin(StrEnum):
    AUTOMATED = auto()
    ADMIN = auto()


class NotificationActionStatus(StrEnum):
    PENDING = auto()
    ACCEPTED = auto()
    REJECTED = auto()
    CANCELED = auto()


class NotificationKind(StrEnum):
    # ACHIEVEMENT_EARNED = auto()
    # FROZEN_DAYS_REFILLED = auto()
    # ADMIN_BROADCAST = auto()
    STUDENT_INVITATION_RECEIVED = auto()
    STUDENT_INVITATION_ANSWERED = auto()
    STUDY_ROOM_JOIN_REQUESTED = auto()
    STUDY_ROOM_USER_JOINED = auto()
    STUDY_ROOM_USER_LEFT = auto()
    STUDY_ROOM_USER_REMOVED_BY_ADMIN = auto()
    STUDY_ROOM_JOIN_REQUEST_REJECTED = auto()
    STUDY_ROOM_JOIN_REQUEST_REJECTED_BY_ADMIN = auto()
    COUNSELOR_RELATION_DISCONNECTED = auto()
    EXAM_ANALYSIS_COMPLETED = auto()


class AudienceKind(StrEnum):
    ALL_ACTIVE = auto()


class CampaignStatus(StrEnum):
    PENDING = auto()
    PROCESSING = auto()
    RETRY = auto()
    COMPLETED = auto()
    FAILED = auto()


_ACTIONABLE_NOTIFICATION_KINDS = frozenset(
    {
        NotificationKind.STUDENT_INVITATION_RECEIVED,
        NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
    }
)


def validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise errors.InvalidNotification(
            "notification timestamps must be timezone-aware UTC"
        )


def normalize_content(value: str, *, field: str, maximum: int) -> str:
    normalized = value.strip()
    if not normalized:
        raise errors.InvalidNotification(f"{field} is required")

    if len(normalized) > maximum:
        raise errors.InvalidNotification(f"{field} is too long")

    return normalized


@dataclass(frozen=True, kw_only=True)
class NotificationMessage:
    notification_id: NotificationId
    kind: NotificationKind
    origin: NotificationOrigin
    recipient_id: RecipientId | None
    source_event_id: UUID | None
    title: str | None
    body: str | None
    metadata: NotificationMetadata
    published_at: datetime
    action_status: NotificationActionStatus | None = None
    action_entity_id: UUID | None = None

    def __post_init__(self) -> None:
        validate_utc(self.published_at)
        automated = self.origin is NotificationOrigin.AUTOMATED
        if automated:
            if self.recipient_id is None or self.source_event_id is None:
                raise errors.InvalidNotification(
                    "automated notifications require a recipient and source event"
                )

            if self.title is not None or self.body is not None:
                raise errors.InvalidNotification(
                    "automated notification copy is rendered by the client"
                )

            actionable = self.kind in _ACTIONABLE_NOTIFICATION_KINDS
            if actionable != (self.action_status is not None):
                raise errors.InvalidNotification(
                    "actionable notifications require an action status"
                )

            if actionable != (self.action_entity_id is not None):
                raise errors.InvalidNotification(
                    "actionable notifications require an action entity"
                )

            return

        if self.recipient_id is not None or self.source_event_id is not None:
            raise errors.InvalidNotification(
                "admin broadcasts cannot have a direct recipient or source event"
            )

        if self.title is None or self.body is None:
            raise errors.InvalidNotification("admin broadcasts require title and body")

        if self.action_status is not None or self.action_entity_id is not None:
            raise errors.InvalidNotification("admin broadcasts cannot have an action")

        object.__setattr__(
            self, "title", normalize_content(self.title, field="title", maximum=120)
        )
        object.__setattr__(
            self, "body", normalize_content(self.body, field="body", maximum=4000)
        )


@dataclass(frozen=True, kw_only=True)
class NotificationCampaign:
    campaign_id: CampaignId
    channels: frozenset[NotificationChannel]
    audience_kind: AudienceKind
    snapshot_at: datetime
    status: CampaignStatus

    def __post_init__(self) -> None:
        validate_utc(self.snapshot_at)
        if not self.channels:
            raise errors.InvalidNotification("at least one channel is required")
        expected = (
            CampaignStatus.PENDING
            if NotificationChannel.SMS in self.channels
            else CampaignStatus.COMPLETED
        )
        if self.status is not expected:
            raise errors.InvalidCampaignState()
