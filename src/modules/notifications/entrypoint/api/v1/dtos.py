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
    action_status: domain.NotificationActionStatus | None = Field(
        default=None,
        description=(
            "Current action state for actionable notifications; null when the "
            "notification has no frontend action."
        ),
    )
    metadata: Annotated[
        dict[str, str | int],
        Field(
            description="""
            Stable kind-specific metadata. Use `kind` to select the shape:

            - `student_invitation_received`: `invitation_id` (string UUID),
              `student_id` (string UUID).
            - `student_invitation_answered`: `invitation_id` (string UUID),
              `counselor_id` (string UUID), `decision` (string: `accepted` or
              `rejected`).
            - `study_room_join_requested`: `room_id` (string UUID),
              `request_id` (string UUID), `requester_id` (string UUID).
            - `study_room_user_joined`: `room_id` (string UUID), `user_id`
              (string UUID), and optional `accepted_by` (string UUID).
            - `study_room_user_left`: `room_id` (string UUID), `user_id`
              (string UUID).
            - `study_room_user_removed_by_admin`: `room_id` (string UUID),
              `user_id` (string UUID), `removed_by` (string UUID).
            - `study_room_join_request_rejected`: `room_id` (string UUID),
              `request_id` (string UUID).
            - `study_room_join_request_rejected_by_admin`: `room_id` (string
              UUID), `request_id` (string UUID), `requester_id` (string UUID),
              `rejected_by` (string UUID).
            - `counselor_relation_disconnected`: `student_id` (string UUID),
              `counselor_id` (string UUID), `disconnected_by` (string UUID).
            - `exam_analysis_completed`: `exam_analysis_id` (string UUID),
              `student_id` (string UUID).

            Automated notification metadata is intended for client-side copy and
            navigation. UUID values are serialized as strings.

            """
        ),
    ]
    published_at: datetime
    is_read: bool


class NotificationPageOut(BaseModel):
    items: tuple[NotificationOut, ...]
    unread_count: Annotated[
        int,
        Field(
            ge=0,
            description=(
                "Total visible unread notifications before pagination, independent "
                "of the unread-only filter."
            ),
        ),
    ]
    next_cursor: Annotated[
        str | None,
        Field(description="Opaque cursor for the next page; null on the last page."),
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
