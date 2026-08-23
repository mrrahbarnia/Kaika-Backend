from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.modules.identity import domain

NOW = datetime(2026, 8, 16, 12, tzinfo=UTC)


def user() -> domain.User:
    return domain.User(
        user_id=domain.UserId(uuid4()),
        challenge_id=domain.OtpChallengeId(uuid4()),
        first_name="  Ali ",
        last_name=" Ahmadi  ",
        phone_number=domain.PhoneNumber("09121234567"),
        password_hash="bcrypt-hash",
        role=domain.PlatformRole.USER,
        invitation_code=domain.InvitationCode("ABCDEFGH2345"),
        invited_by_user_id=domain.UserId(uuid4()),
        registered_at=NOW,
    )


@pytest.mark.domain
@pytest.mark.parametrize(
    "raw",
    ["09121234567", "989121234567", "+989121234567"],
)
def test_phone_number_is_canonicalized(raw: str) -> None:
    assert str(domain.PhoneNumber(raw)) == "+989121234567"


@pytest.mark.domain
@pytest.mark.parametrize("raw", ["", "9121234567", "+98121234567", "09123"])
def test_invalid_phone_number_is_rejected(raw: str) -> None:
    with pytest.raises(domain.InvalidPhoneNumber):
        domain.PhoneNumber(raw)


@pytest.mark.domain
def test_registration_creates_pending_user_and_event() -> None:
    aggregate = user()

    assert aggregate.first_name == "Ali"
    assert aggregate.last_name == "Ahmadi"
    assert aggregate.role is domain.PlatformRole.USER
    assert aggregate.status is domain.AccountStatus.PENDING_ACTIVATION
    assert aggregate.is_active is False
    recorded = aggregate.collect_events()
    assert len(recorded) == 1
    assert isinstance(recorded[0], domain.UserRegistered)


@pytest.mark.domain
def test_activation_is_idempotent() -> None:
    aggregate = user()
    aggregate.collect_events()
    activated_at = NOW + timedelta(minutes=1)

    aggregate.activate(at=activated_at)
    aggregate.activate(at=activated_at + timedelta(seconds=1))

    assert aggregate.status is domain.AccountStatus.ACTIVE
    assert aggregate.updated_at == activated_at
    events = aggregate.collect_events()
    assert [type(event) for event in events] == [
        domain.UserActivated,
        domain.InvitedUserActivated,
    ]
    assert events[0].occurred_at == activated_at


@pytest.mark.domain
def test_activation_without_referral_records_only_general_fact() -> None:
    aggregate = domain.User(
        user_id=domain.UserId(uuid4()),
        challenge_id=domain.OtpChallengeId(uuid4()),
        first_name="Ali",
        last_name="Ahmadi",
        phone_number=domain.PhoneNumber("09121234567"),
        password_hash="hash",
        role=domain.PlatformRole.USER,
        invitation_code=domain.InvitationCode("ABCDEFGH2345"),
        invited_by_user_id=None,
        registered_at=NOW,
    )
    aggregate.collect_events()

    aggregate.activate(at=NOW + timedelta(minutes=1))

    [event] = aggregate.collect_events()
    assert isinstance(event, domain.UserActivated)


@pytest.mark.domain
def test_pending_user_records_resend_event() -> None:
    aggregate = user()
    aggregate.collect_events()
    challenge_id = domain.OtpChallengeId(uuid4())

    aggregate.request_otp_resend(
        challenge_id=challenge_id,
        at=NOW + timedelta(minutes=1),
    )

    [event] = aggregate.collect_events()
    assert isinstance(event, domain.UserOTPResendRequested)
    assert event.challenge_id == challenge_id


@pytest.mark.domain
def test_active_user_cannot_request_resend() -> None:
    aggregate = user()
    aggregate.activate(at=NOW + timedelta(minutes=1))

    with pytest.raises(domain.OTPNotAllowed):
        aggregate.request_otp_resend(
            challenge_id=domain.OtpChallengeId(uuid4()),
            at=NOW + timedelta(minutes=2),
        )


@pytest.mark.domain
def test_identity_timestamps_must_be_utc() -> None:
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        domain.User(
            user_id=domain.UserId(uuid4()),
            challenge_id=domain.OtpChallengeId(uuid4()),
            first_name="Ali",
            last_name="Ahmadi",
            phone_number=domain.PhoneNumber("09121234567"),
            password_hash="hash",
            role=domain.PlatformRole.COUNSELOR,
            invitation_code=domain.InvitationCode("ABCDEFGH2345"),
            invited_by_user_id=domain.UserId(uuid4()),
            registered_at=NOW.replace(tzinfo=None),
        )


@pytest.mark.domain
def test_admin_role_is_not_available_for_public_registration() -> None:
    with pytest.raises(domain.InvalidUserData, match="not available"):
        domain.User(
            user_id=domain.UserId(uuid4()),
            challenge_id=domain.OtpChallengeId(uuid4()),
            first_name="Ali",
            last_name="Ahmadi",
            phone_number=domain.PhoneNumber("09121234567"),
            password_hash="hash",
            role=domain.PlatformRole.ADMIN,
            invitation_code=domain.InvitationCode("ABCDEFGH2345"),
            invited_by_user_id=domain.UserId(uuid4()),
            registered_at=NOW,
        )


@pytest.mark.domain
@pytest.mark.parametrize("password", ["short7", "🙂" * 19])
def test_invalid_password_boundaries(password: str) -> None:
    with pytest.raises(domain.InvalidPassword):
        domain.validate_password(password)


@pytest.mark.domain
def test_eight_character_password_is_valid() -> None:
    domain.validate_password("12345678")
