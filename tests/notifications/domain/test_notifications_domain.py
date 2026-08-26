from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from src.modules.notifications import domain


def _now() -> datetime:
    return datetime(2026, 8, 26, 12, tzinfo=UTC)


@pytest.mark.domain
def test_automated_persian_templates_render_typed_metadata() -> None:
    achievement = domain.achievement_earned(code="consistency", level=2)
    frozen = domain.frozen_days_refilled(frozen_days=3)
    invitation = domain.counselor_invitation_received(
        invitation_id=str(uuid4()), counselor_id=str(uuid4())
    )
    accepted = domain.counselor_invitation_answered(
        invitation_id=str(uuid4()), student_id=str(uuid4()), decision="accepted"
    )
    rejected = domain.counselor_invitation_answered(
        invitation_id=str(uuid4()), student_id=str(uuid4()), decision="rejected"
    )

    assert achievement.title == "دستاورد جدید"
    assert achievement.metadata == {
        "achievement_code": "consistency",
        "achievement_level": 2,
    }
    assert frozen.metadata == {"frozen_days": 3}
    assert invitation.title == "درخواست جدید مشاور"
    assert "پذیرفت" in accepted.body
    assert "رد کرد" in rejected.body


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


@pytest.mark.domain
def test_message_validates_content_origin_and_utc() -> None:
    with pytest.raises(domain.InvalidNotification):
        domain.NotificationMessage(
            notification_id=domain.NotificationId(uuid4()),
            kind=domain.NotificationKind.ADMIN_BROADCAST,
            origin=domain.NotificationOrigin.ADMIN,
            recipient_id=None,
            source_event_id=None,
            title="   ",
            body="body",
            metadata={},
            published_at=_now(),
        )
    with pytest.raises(domain.InvalidNotification):
        domain.NotificationMessage(
            notification_id=domain.NotificationId(uuid4()),
            kind=domain.NotificationKind.ADMIN_BROADCAST,
            origin=domain.NotificationOrigin.ADMIN,
            recipient_id=None,
            source_event_id=None,
            title="title",
            body="body",
            metadata={},
            published_at=datetime(
                2026, 8, 26, 12, tzinfo=timezone(timedelta(hours=1))
            ),
        )
