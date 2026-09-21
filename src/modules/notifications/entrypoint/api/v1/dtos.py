from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .... import domain


class AllActiveAudienceIn(BaseModel):
    kind: Literal["all_active"]


class CreateCampaignIn(BaseModel):
    title: Annotated[str, Field(min_length=1, max_length=120)]
    body: Annotated[str, Field(min_length=1, max_length=4000)]
    channels: Annotated[set[domain.NotificationChannel], Field(min_length=1)]
    audience: AllActiveAudienceIn


class NotificationOut(BaseModel):
    notification_id: domain.NotificationId
    kind: domain.NotificationKind
    origin: domain.NotificationOrigin
    metadata: Annotated[
        dict[str, str | int],
        Field(
            description=(
                "Stable kind-specific values used by clients to render copy and "
                "navigate to the referenced resource."
            )
        ),
    ]
    published_at: datetime
    is_read: bool
    read_at: datetime | None


class NotificationPageOut(BaseModel):
    items: tuple[NotificationOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description="Opaque cursor for the next page; null on the last page."
        ),
    ]


class CampaignOut(BaseModel):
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
