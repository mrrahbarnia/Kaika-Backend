from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.modules.identity import domain

NOW = datetime(2026, 8, 16, 12, tzinfo=UTC)


def user(*, role: domain.PlatformRole = domain.PlatformRole.USER) -> domain.User:
    return domain.User.from_verified_registration(
        user_id=domain.UserId(uuid4()),
        first_name="  Ali ",
        last_name=" Ahmadi  ",
        phone_number=domain.PhoneNumber("09121234567"),
        password_hash="bcrypt-hash",
        role=role,
        invitation_code=domain.InvitationCode("ABCDEFGH2345"),
        invited_by_user_id=domain.UserId(uuid4()),
        avatar="avatar-1",
        curriculum_id=(
            domain.CurriculumId(uuid4())
            if role is domain.PlatformRole.USER
            else None
        ),
        registered_at=NOW,
        completed_at=NOW + timedelta(minutes=1),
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
def test_student_profile_requires_curriculum_and_records_activation() -> None:
    aggregate = user()

    assert aggregate.first_name == "Ali"
    assert aggregate.last_name == "Ahmadi"
    assert aggregate.role is domain.PlatformRole.USER
    assert aggregate.status is domain.AccountStatus.ACTIVE
    assert aggregate.is_active is True
    assert aggregate.curriculum_id is not None
    recorded = aggregate.collect_events()
    assert [type(event) for event in recorded] == [
        domain.UserActivated,
        domain.InvitedUserActivated,
    ]


@pytest.mark.domain
def test_student_profile_without_curriculum_is_rejected() -> None:
    with pytest.raises(domain.InvalidUserData, match="curriculum is required"):
        domain.User.from_verified_registration(
            user_id=domain.UserId(uuid4()),
            first_name="Ali",
            last_name="Ahmadi",
            phone_number=domain.PhoneNumber("09121234567"),
            password_hash="hash",
            role=domain.PlatformRole.USER,
            invitation_code=domain.InvitationCode("ABCDEFGH2345"),
            invited_by_user_id=None,
            avatar="avatar",
            curriculum_id=None,
            registered_at=NOW,
            completed_at=NOW + timedelta(minutes=1),
        )


@pytest.mark.domain
def test_counselor_profile_rejects_curriculum() -> None:
    with pytest.raises(domain.InvalidUserData, match="only available for students"):
        domain.User.from_verified_registration(
            user_id=domain.UserId(uuid4()),
            first_name="Ali",
            last_name="Ahmadi",
            phone_number=domain.PhoneNumber("09121234567"),
            password_hash="hash",
            role=domain.PlatformRole.COUNSELOR,
            invitation_code=domain.InvitationCode("ABCDEFGH2345"),
            invited_by_user_id=None,
            avatar="avatar",
            curriculum_id=domain.CurriculumId(uuid4()),
            registered_at=NOW,
            completed_at=NOW + timedelta(minutes=1),
        )


@pytest.mark.domain
def test_student_can_change_curriculum() -> None:
    aggregate = user()
    aggregate.collect_events()
    curriculum_id = domain.CurriculumId(uuid4())
    changed_at = NOW + timedelta(minutes=2)
    aggregate.change_curriculum(curriculum_id, at=changed_at)
    assert aggregate.curriculum_id == curriculum_id
    assert aggregate.updated_at == changed_at
    recorded = aggregate.collect_events()
    assert len(recorded) == 1
    event = recorded[0]
    assert isinstance(event, domain.StudentProfileChanged)
    assert event.user_id == aggregate.user_id
    assert event.first_name == "Ali"
    assert event.last_name == "Ahmadi"
    assert event.curriculum_id == curriculum_id
    assert event.occurred_at == changed_at


@pytest.mark.domain
def test_reselecting_current_curriculum_is_an_idempotent_no_op() -> None:
    aggregate = user()
    aggregate.collect_events()
    original_curriculum_id = aggregate.curriculum_id
    original_updated_at = aggregate.updated_at
    assert original_curriculum_id is not None

    aggregate.change_curriculum(
        original_curriculum_id, at=NOW + timedelta(minutes=2)
    )

    assert aggregate.updated_at == original_updated_at
    assert aggregate.collect_events() == []


@pytest.mark.domain
def test_counselor_cannot_change_curriculum() -> None:
    aggregate = user(role=domain.PlatformRole.COUNSELOR)
    with pytest.raises(domain.InvalidUserData, match="only available for students"):
        aggregate.change_curriculum(
            domain.CurriculumId(uuid4()), at=NOW + timedelta(minutes=2)
        )


@pytest.mark.domain
def test_identity_timestamps_must_be_utc() -> None:
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        domain.User.from_verified_registration(
            user_id=domain.UserId(uuid4()),
            first_name="Ali",
            last_name="Ahmadi",
            phone_number=domain.PhoneNumber("09121234567"),
            password_hash="hash",
            role=domain.PlatformRole.COUNSELOR,
            invitation_code=domain.InvitationCode("ABCDEFGH2345"),
            invited_by_user_id=domain.UserId(uuid4()),
            avatar="avatar",
            curriculum_id=None,
            registered_at=NOW.replace(tzinfo=None),
            completed_at=NOW,
        )


@pytest.mark.domain
def test_admin_role_is_not_available_for_public_registration() -> None:
    with pytest.raises(domain.InvalidUserData, match="not available"):
        domain.User.from_verified_registration(
            user_id=domain.UserId(uuid4()),
            first_name="Ali",
            last_name="Ahmadi",
            phone_number=domain.PhoneNumber("09121234567"),
            password_hash="hash",
            role=domain.PlatformRole.ADMIN,
            invitation_code=domain.InvitationCode("ABCDEFGH2345"),
            invited_by_user_id=domain.UserId(uuid4()),
            avatar="avatar",
            curriculum_id=None,
            registered_at=NOW,
            completed_at=NOW + timedelta(minutes=1),
        )


@pytest.mark.domain
@pytest.mark.parametrize("password", ["short7", "🙂" * 19])
def test_invalid_password_boundaries(password: str) -> None:
    with pytest.raises(domain.InvalidPassword):
        domain.validate_password(password)


@pytest.mark.domain
def test_eight_character_password_is_valid() -> None:
    domain.validate_password("12345678")
