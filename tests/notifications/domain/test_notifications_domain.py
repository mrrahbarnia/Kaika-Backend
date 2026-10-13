from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from src.modules.notifications import domain


def _now() -> datetime:
    return datetime(2026, 8, 26, 12, tzinfo=UTC)


def _automated_message(
    *,
    kind: domain.NotificationKind,
    action_status: domain.NotificationActionStatus | None = None,
    action_entity_id: UUID | None = None,
) -> domain.NotificationMessage:
    return domain.NotificationMessage(
        notification_id=domain.NotificationId(uuid4()),
        kind=kind,
        origin=domain.NotificationOrigin.AUTOMATED,
        recipient_id=domain.RecipientId(uuid4()),
        source_event_id=uuid4(),
        title=None,
        body=None,
        metadata={},
        published_at=_now(),
        action_status=action_status,
        action_entity_id=action_entity_id,
    )


@pytest.mark.domain
def test_automated_message_requires_metadata_only_content() -> None:
    recipient_id = domain.RecipientId(uuid4())
    source_event_id = uuid4()
    metadata: domain.NotificationMetadata = {
        "room_id": str(uuid4()),
        "request_id": str(uuid4()),
        "requester_id": str(uuid4()),
    }
    message = domain.NotificationMessage(
        notification_id=domain.NotificationId(uuid4()),
        kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
        origin=domain.NotificationOrigin.AUTOMATED,
        recipient_id=recipient_id,
        source_event_id=source_event_id,
        title=None,
        body=None,
        metadata=metadata,
        published_at=_now(),
        action_status=domain.NotificationActionStatus.PENDING,
        action_entity_id=uuid4(),
    )

    assert message.metadata == metadata
    assert message.title is None
    assert message.body is None

    with pytest.raises(domain.InvalidNotification):
        domain.NotificationMessage(
            notification_id=domain.NotificationId(uuid4()),
            kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
            origin=domain.NotificationOrigin.AUTOMATED,
            recipient_id=recipient_id,
            source_event_id=source_event_id,
            title="Backend copy",
            body=None,
            metadata=metadata,
            published_at=_now(),
            action_status=domain.NotificationActionStatus.PENDING,
            action_entity_id=uuid4(),
        )


@pytest.mark.domain
def test_notification_action_fields_match_notification_kind() -> None:
    with pytest.raises(domain.InvalidNotification):
        _automated_message(
            kind=domain.NotificationKind.STUDY_ROOM_JOIN_REQUESTED,
            action_entity_id=uuid4(),
        )

    with pytest.raises(domain.InvalidNotification):
        _automated_message(
            kind=domain.NotificationKind.STUDY_ROOM_USER_LEFT,
            action_status=domain.NotificationActionStatus.PENDING,
            action_entity_id=uuid4(),
        )

    actionless = _automated_message(
        kind=domain.NotificationKind.STUDY_ROOM_USER_LEFT,
    )
    assert actionless.action_status is None
    assert actionless.action_entity_id is None

    exam_completed = _automated_message(
        kind=domain.NotificationKind.EXAM_ANALYSIS_COMPLETED,
    )
    assert exam_completed.action_status is None
    assert exam_completed.action_entity_id is None


@pytest.mark.domain
def test_campaign_requires_channels_and_derives_initial_state() -> None:
    campaign_id = domain.CampaignId(uuid4())
    system = domain.NotificationCampaign(
        campaign_id=campaign_id,
        channels=frozenset({domain.NotificationChannel.SYSTEM}),
        audience_kind=domain.AudienceKind.ALL_ACTIVE,
        snapshot_at=_now(),
        status=domain.CampaignStatus.COMPLETED,
    )
    sms = domain.NotificationCampaign(
        campaign_id=campaign_id,
        channels=frozenset({domain.NotificationChannel.SMS}),
        audience_kind=domain.AudienceKind.ALL_ACTIVE,
        snapshot_at=_now(),
        status=domain.CampaignStatus.PENDING,
    )

    assert system.status is domain.CampaignStatus.COMPLETED
    assert sms.status is domain.CampaignStatus.PENDING
    with pytest.raises(domain.InvalidNotification):
        domain.NotificationCampaign(
            campaign_id=campaign_id,
            channels=frozenset(),
            audience_kind=domain.AudienceKind.ALL_ACTIVE,
            snapshot_at=_now(),
            status=domain.CampaignStatus.COMPLETED,
        )
    with pytest.raises(domain.InvalidCampaignState):
        domain.NotificationCampaign(
            campaign_id=campaign_id,
            channels=frozenset({domain.NotificationChannel.SMS}),
            audience_kind=domain.AudienceKind.ALL_ACTIVE,
            snapshot_at=_now(),
            status=domain.CampaignStatus.COMPLETED,
        )


# @pytest.mark.domain
# def test_message_validates_content_origin_and_utc() -> None:
#     with pytest.raises(domain.InvalidNotification):
#         domain.NotificationMessage(
#             notification_id=domain.NotificationId(uuid4()),
#             kind=domain.NotificationKind.ADMIN_BROADCAST,
#             origin=domain.NotificationOrigin.ADMIN,
#             recipient_id=None,
#             source_event_id=None,
#             title="   ",
#             body="body",
#             metadata={},
#             published_at=_now(),
#         )
#     with pytest.raises(domain.InvalidNotification):
#         domain.NotificationMessage(
#             notification_id=domain.NotificationId(uuid4()),
#             kind=domain.NotificationKind.ADMIN_BROADCAST,
#             origin=domain.NotificationOrigin.ADMIN,
#             recipient_id=None,
#             source_event_id=None,
#             title="title",
#             body=None,
#             metadata={},
#             published_at=_now(),
#         )
#     with pytest.raises(domain.InvalidNotification):
#         domain.NotificationMessage(
#             notification_id=domain.NotificationId(uuid4()),
#             kind=domain.NotificationKind.ADMIN_BROADCAST,
#             origin=domain.NotificationOrigin.ADMIN,
#             recipient_id=None,
#             source_event_id=None,
#             title="title",
#             body="body",
#             metadata={},
#             published_at=datetime(
#                 2026, 8, 26, 12, tzinfo=timezone(timedelta(hours=1))
#             ),
#         )
