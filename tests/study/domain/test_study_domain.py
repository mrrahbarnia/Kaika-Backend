from datetime import UTC, date, datetime, timedelta
from typing import Any, Self
from uuid import UUID, uuid4

import pytest

from src.modules.study import application, domain
from src.modules.study.infra.repository import (
    DailyStudyStatisticProjection,
    MonthlyStudyStatisticProjection,
)

NOW = datetime.now(tz=UTC)


def uid() -> domain.UserId:
    return domain.UserId(uuid4())


def rid() -> domain.RoomId:
    return domain.RoomId(uuid4())


def room(
    *,
    owner: domain.UserId | None = None,
    capacity: int | None = 3,
    visibility: domain.RoomVisibility = domain.RoomVisibility.VISIBLE,
    policy: domain.RoomJoinPolicy = domain.RoomJoinPolicy.OPEN,
) -> domain.StudyRoom:
    return domain.StudyRoom(
        room_id=rid(),
        owner_id=owner or uid(),
        name="Any name",
        image="room-image",
        visibility=visibility,
        join_policy=policy,
        capacity=capacity,
        invitation_code="constant-code",
        created_at=NOW,
        description=None,
    )


def test_room_creation_makes_owner_and_records_events() -> None:
    owner = uid()
    aggregate = room(owner=owner)

    assert aggregate.owner_id == owner
    assert aggregate.active_member_count == 1
    assert aggregate.memberships[0].role is domain.MembershipRole.OWNER
    assert [type(event).__name__ for event in aggregate.events] == ["StudyRoomCreated"]


@pytest.mark.parametrize("image", ["", "   ", "x" * 256])
def test_room_image_must_be_nonblank_and_at_most_255_characters(image: str) -> None:
    with pytest.raises(domain.InvalidRoomConfiguration, match="room image"):
        domain.StudyRoom(
            room_id=rid(),
            owner_id=uid(),
            name="Any name",
            image=image,
            visibility=domain.RoomVisibility.VISIBLE,
            join_policy=domain.RoomJoinPolicy.OPEN,
            capacity=3,
            invitation_code="constant-code",
            created_at=NOW,
            description=None,
        )


def test_hidden_open_room_admits_immediately_without_code() -> None:
    owner = uid()
    aggregate = room(owner=owner, visibility=domain.RoomVisibility.HIDDEN)
    aggregate.collect_events()
    member = uid()

    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=1))
    assert aggregate.active_membership(member)
    event = aggregate.events[-1]
    assert isinstance(event, domain.UserJoinedStudyRoom)
    assert event.owner_id == owner
    assert event.accepted_by is None
    assert event.request_id is None


def test_hidden_approval_room_creates_request_without_code() -> None:
    aggregate = room(
        visibility=domain.RoomVisibility.HIDDEN,
        policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED,
    )
    applicant = uid()
    request_id = domain.JoinRequestId(uuid4())

    aggregate.request_join(
        request_id=request_id,
        user_id=applicant,
        at=NOW + timedelta(minutes=1),
    )
    assert aggregate.active_membership(applicant) is None
    assert aggregate.join_requests[-1].status is domain.JoinRequestStatus.PENDING


def test_visible_approval_room_creates_request_without_code() -> None:
    owner = uid()
    aggregate = room(owner=owner, policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED)
    applicant = uid()

    aggregate.request_join(
        request_id=domain.JoinRequestId(uuid4()),
        user_id=applicant,
        at=NOW + timedelta(minutes=1),
    )

    assert aggregate.active_membership(applicant) is None
    assert aggregate.join_requests[-1].status is domain.JoinRequestStatus.PENDING
    event = aggregate.events[-1]
    assert isinstance(event, domain.StudyRoomJoinRequested)
    assert event.owner_id == owner


def test_join_request_captures_owner_after_ownership_transfer() -> None:
    previous_owner = uid()
    new_owner = uid()
    applicant = uid()
    aggregate = room(
        owner=previous_owner,
        policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED,
    )
    new_owner_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=new_owner_request_id,
        user_id=new_owner,
        at=NOW + timedelta(minutes=1),
    )
    aggregate.accept_join_request(
        request_id=new_owner_request_id,
        decided_by=previous_owner,
        at=NOW + timedelta(minutes=2),
    )
    aggregate.transfer_ownership(
        current_owner_id=previous_owner,
        new_owner_id=new_owner,
        at=NOW + timedelta(minutes=3),
    )

    aggregate.request_join(
        request_id=domain.JoinRequestId(uuid4()),
        user_id=applicant,
        at=NOW + timedelta(minutes=4),
    )

    event = aggregate.events[-1]
    assert isinstance(event, domain.StudyRoomJoinRequested)
    assert event.owner_id == new_owner


def test_join_event_captures_owner_and_accepting_moderator() -> None:
    owner = uid()
    admin = uid()
    owner_accepted_user = uid()
    admin_accepted_user = uid()
    aggregate = room(
        owner=owner,
        capacity=4,
        policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED,
    )

    admin_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=admin_request_id,
        user_id=admin,
        at=NOW + timedelta(minutes=1),
    )
    aggregate.accept_join_request(
        request_id=admin_request_id,
        decided_by=owner,
        at=NOW + timedelta(minutes=2),
    )
    aggregate.assign_admin(
        user_id=admin,
        assigned_by=owner,
        at=NOW + timedelta(minutes=3),
    )
    aggregate.collect_events()

    owner_decided_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=owner_decided_request_id,
        user_id=owner_accepted_user,
        at=NOW + timedelta(minutes=4),
    )
    aggregate.accept_join_request(
        request_id=owner_decided_request_id,
        decided_by=owner,
        at=NOW + timedelta(minutes=5),
    )
    owner_event = aggregate.events[-1]

    admin_decided_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=admin_decided_request_id,
        user_id=admin_accepted_user,
        at=NOW + timedelta(minutes=6),
    )
    aggregate.accept_join_request(
        request_id=admin_decided_request_id,
        decided_by=admin,
        at=NOW + timedelta(minutes=7),
    )
    admin_event = aggregate.events[-1]

    assert isinstance(owner_event, domain.UserJoinedStudyRoom)
    assert owner_event.owner_id == owner
    assert owner_event.accepted_by == owner
    assert owner_event.request_id == owner_decided_request_id
    assert isinstance(admin_event, domain.UserJoinedStudyRoom)
    assert admin_event.owner_id == owner
    assert admin_event.accepted_by == admin
    assert admin_event.request_id == admin_decided_request_id


def test_join_request_rejection_captures_owner_and_actual_moderator() -> None:
    owner = uid()
    admin = uid()
    owner_rejected_user = uid()
    admin_rejected_user = uid()
    aggregate = room(owner=owner, policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED)
    admin_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=admin_request_id,
        user_id=admin,
        at=NOW + timedelta(minutes=1),
    )
    aggregate.accept_join_request(
        request_id=admin_request_id,
        decided_by=owner,
        at=NOW + timedelta(minutes=2),
    )
    aggregate.assign_admin(
        user_id=admin,
        assigned_by=owner,
        at=NOW + timedelta(minutes=3),
    )
    aggregate.collect_events()

    owner_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=owner_request_id,
        user_id=owner_rejected_user,
        at=NOW + timedelta(minutes=4),
    )
    aggregate.reject_join_request(
        request_id=owner_request_id,
        decided_by=owner,
        at=NOW + timedelta(minutes=5),
    )
    owner_event = aggregate.events[-1]

    admin_request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=admin_request_id,
        user_id=admin_rejected_user,
        at=NOW + timedelta(minutes=6),
    )
    aggregate.reject_join_request(
        request_id=admin_request_id,
        decided_by=admin,
        at=NOW + timedelta(minutes=7),
    )
    admin_event = aggregate.events[-1]

    assert isinstance(owner_event, domain.StudyRoomJoinRequestRejected)
    assert owner_event.owner_id == owner
    assert owner_event.rejected_by == owner
    assert isinstance(admin_event, domain.StudyRoomJoinRequestRejected)
    assert admin_event.owner_id == owner
    assert admin_event.rejected_by == admin


def test_unlimited_room_accepts_members_without_a_capacity_ceiling() -> None:
    aggregate = room(capacity=None)

    for offset in range(1, 25):
        aggregate.join_open(user_id=uid(), at=NOW + timedelta(minutes=offset))

    assert aggregate.capacity is None
    assert aggregate.active_member_count == 25


@pytest.mark.parametrize("capacity", [0, -1])
def test_configured_capacity_must_be_positive(capacity: int) -> None:
    with pytest.raises(domain.InvalidRoomConfiguration):
        room(capacity=capacity)


def test_approval_room_request_does_not_consume_capacity_and_admin_can_accept() -> None:
    owner = uid()
    aggregate = room(
        owner=owner, capacity=3, policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED
    )
    admin, applicant = uid(), uid()
    admin_request = domain.JoinRequestId(uuid4())

    aggregate.request_join(
        request_id=admin_request, user_id=admin, at=NOW + timedelta(minutes=1)
    )

    aggregate.accept_join_request(
        request_id=admin_request, decided_by=owner, at=NOW + timedelta(minutes=2)
    )

    aggregate.assign_admin(
        user_id=admin, assigned_by=owner, at=NOW + timedelta(minutes=3)
    )

    request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=request_id, user_id=applicant, at=NOW + timedelta(minutes=4)
    )
    assert aggregate.active_member_count == 2

    aggregate.accept_join_request(
        request_id=request_id, decided_by=admin, at=NOW + timedelta(minutes=5)
    )
    assert aggregate.active_member_count == 3


def test_capacity_is_rechecked_when_request_is_accepted() -> None:
    owner, first, waiting = uid(), uid(), uid()
    aggregate = room(
        owner=owner, capacity=2, policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED
    )

    request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=request_id, user_id=waiting, at=NOW + timedelta(minutes=1)
    )

    first_request = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=first_request, user_id=first, at=NOW + timedelta(minutes=2)
    )

    aggregate.accept_join_request(
        request_id=first_request, decided_by=owner, at=NOW + timedelta(minutes=3)
    )
    with pytest.raises(domain.RoomCapacityReached):
        aggregate.accept_join_request(
            request_id=request_id, decided_by=owner, at=NOW + timedelta(minutes=4)
        )


def test_non_moderator_cannot_accept_join_request() -> None:
    owner, member, applicant = uid(), uid(), uid()
    aggregate = room(owner=owner, policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED)

    member_request = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=member_request, user_id=member, at=NOW + timedelta(minutes=1)
    )

    aggregate.accept_join_request(
        request_id=member_request, decided_by=owner, at=NOW + timedelta(minutes=2)
    )

    request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=request_id, user_id=applicant, at=NOW + timedelta(minutes=3)
    )

    with pytest.raises(domain.RoomModeratorRequired):
        aggregate.accept_join_request(
            request_id=request_id, decided_by=member, at=NOW + timedelta(minutes=4)
        )


def test_owner_must_transfer_before_leaving_when_members_exist() -> None:
    owner, member = uid(), uid()
    aggregate = room(owner=owner)

    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=1))
    with pytest.raises(domain.OwnershipTransferRequired):
        aggregate.leave(user_id=owner, at=NOW + timedelta(minutes=2))

    aggregate.transfer_ownership(
        current_owner_id=owner, new_owner_id=member, at=NOW + timedelta(minutes=3)
    )

    aggregate.leave(user_id=owner, at=NOW + timedelta(minutes=4))

    assert aggregate.owner_id == member
    assert aggregate.active_membership(owner) is None


def test_only_owner_leaving_preserves_history_and_soft_deletes() -> None:
    owner = uid()
    aggregate = room(owner=owner)
    aggregate.collect_events()

    aggregate.leave(user_id=owner, at=NOW + timedelta(minutes=1))

    assert aggregate.status is domain.RoomStatus.SOFT_DELETED
    assert aggregate.memberships[0].status is domain.MembershipStatus.LEFT
    assert [type(event).__name__ for event in aggregate.events] == [
        "StudyRoomSoftDeleted",
        "UserLeftStudyRoom",
    ]
    event = aggregate.events[-1]
    assert isinstance(event, domain.UserLeftStudyRoom)
    assert event.owner_id == owner


def test_member_leave_captures_current_owner() -> None:
    owner = uid()
    member = uid()
    aggregate = room(owner=owner)
    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=1))
    aggregate.leave(user_id=member, at=NOW + timedelta(minutes=2))

    event = aggregate.events[-1]
    assert isinstance(event, domain.UserLeftStudyRoom)
    assert event.owner_id == owner


def test_member_can_leave_and_rejoin_without_erasing_history() -> None:
    member = uid()
    aggregate = room()

    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=1))
    aggregate.leave(user_id=member, at=NOW + timedelta(minutes=2))
    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=3))

    histories = [m for m in aggregate.memberships if m.user_id == member]

    assert len(histories) == 2
    assert histories[0].status is domain.MembershipStatus.LEFT
    assert histories[1].status is domain.MembershipStatus.ACTIVE


def test_session_is_terminal_and_global_policy_rejects_second_active_session() -> None:
    catalog_id = domain.CatalogId(uuid4())
    session = domain.StudySession(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
        mode=domain.StudySessionMode.OPEN_ENDED,
        catalog_id=catalog_id,
    )

    started = session.events[0]
    assert isinstance(started, domain.StudySessionStarted)
    assert started.catalog_id == catalog_id

    with pytest.raises(domain.SessionNotAllowed):
        domain.ActiveSessionPolicy.ensure_can_start(session)

    session.complete(at=NOW + timedelta(hours=1))

    assert session.status is domain.StudySessionStatus.COMPLETED
    completed = session.events[-1]
    assert isinstance(completed, domain.StudySessionCompleted)
    assert completed.catalog_id == catalog_id

    domain.ActiveSessionPolicy.ensure_can_start(session)
    session.complete(at=NOW + timedelta(hours=2))
    assert len(session.events) == 2


def test_timer_session_deadline_staleness_and_completion_cap() -> None:
    session = domain.StudySession(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
        mode=domain.StudySessionMode.TIMER,
        catalog_id=domain.CatalogId(uuid4()),
        planned_duration_minutes=25,
    )

    assert session.stale_at(
        max_open_session_minutes=240, timer_grace_minutes=30
    ) == NOW + timedelta(minutes=55)
    assert not session.is_overdue(
        at=NOW + timedelta(minutes=55) - timedelta(microseconds=1),
        max_open_session_minutes=240,
        timer_grace_minutes=30,
    )
    assert session.is_overdue(
        at=NOW + timedelta(minutes=55),
        max_open_session_minutes=240,
        timer_grace_minutes=30,
    )

    session.complete(at=NOW + timedelta(minutes=40))

    assert session.completed_at == NOW + timedelta(minutes=25)
    completed = session.events[-1]
    assert isinstance(completed, domain.StudySessionCompleted)
    assert completed.completed_at == NOW + timedelta(minutes=25)
    assert completed.occurred_at == NOW + timedelta(minutes=40)


def test_open_session_becomes_terminal_stale_at_discovery_time() -> None:
    session = domain.StudySession(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
        mode=domain.StudySessionMode.OPEN_ENDED,
        catalog_id=domain.CatalogId(uuid4()),
    )
    discovered_at = NOW + timedelta(hours=5)

    session.mark_stale(
        at=discovered_at,
        max_open_session_minutes=240,
        timer_grace_minutes=30,
    )

    assert session.status is domain.StudySessionStatus.STALE
    assert session.staled_at == discovered_at
    assert len(session.events) == 1
    with pytest.raises(domain.SessionNotAllowed):
        session.complete(at=discovered_at)


@pytest.mark.parametrize(
    ("mode", "planned_duration_minutes"),
    [
        (domain.StudySessionMode.TIMER, None),
        (domain.StudySessionMode.TIMER, 0),
        (domain.StudySessionMode.OPEN_ENDED, 10),
    ],
)
def test_session_mode_validates_planned_duration(
    mode: domain.StudySessionMode, planned_duration_minutes: int | None
) -> None:
    with pytest.raises(ValueError):
        domain.StudySession(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=NOW,
            mode=mode,
            planned_duration_minutes=planned_duration_minutes,
        )


def test_rehydrated_room_does_not_record_creation_events() -> None:
    owner = uid()
    aggregate = room(owner=owner)

    restored = domain.StudyRoom.rehydrate(
        room_id=aggregate.room_id,
        owner_id=owner,
        name=aggregate.name,
        image=aggregate.image,
        description=aggregate.description,
        visibility=aggregate.visibility,
        join_policy=aggregate.join_policy,
        capacity=aggregate.capacity,
        invitation_code=aggregate.invitation_code,
        created_at=aggregate.created_at,
        status=aggregate.status,
        archived_at=aggregate.archived_at,
        deleted_at=aggregate.deleted_at,
        deleted_by=aggregate.deleted_by,
        configuration_version=aggregate.configuration_version,
        memberships=aggregate.memberships,
        join_requests=aggregate.join_requests,
    )

    assert restored.owner_id == owner
    assert restored.events == []


def test_failed_acceptance_leaves_request_pending() -> None:
    owner, admitted, waiting = uid(), uid(), uid()
    aggregate = room(
        owner=owner, capacity=2, policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED
    )
    admitted_request = domain.JoinRequestId(uuid4())
    waiting_request = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=waiting_request, user_id=waiting, at=NOW + timedelta(minutes=1)
    )
    aggregate.request_join(
        request_id=admitted_request,
        user_id=admitted,
        at=NOW + timedelta(minutes=2),
    )
    aggregate.accept_join_request(
        request_id=admitted_request,
        decided_by=owner,
        at=NOW + timedelta(minutes=3),
    )

    with pytest.raises(domain.RoomCapacityReached):
        aggregate.accept_join_request(
            request_id=waiting_request,
            decided_by=owner,
            at=NOW + timedelta(minutes=4),
        )

    request = next(
        item for item in aggregate.join_requests if item.request_id == waiting_request
    )
    assert request.status is domain.JoinRequestStatus.PENDING
    assert request.decided_at is None


def test_study_timestamps_must_be_utc() -> None:
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        domain.StudySession(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=NOW.replace(tzinfo=None),
            mode=domain.StudySessionMode.OPEN_ENDED,
            catalog_id=domain.CatalogId(uuid4()),
        )


def test_study_session_source_validation() -> None:
    catalog_id = domain.CatalogId(uuid4())
    plan_block_id = domain.PlanBlockId(uuid4())

    with pytest.raises(
        ValueError, match="exactly one of catalog_id or plan_block_id is required"
    ):
        domain.StudySession(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=NOW,
            mode=domain.StudySessionMode.OPEN_ENDED,
            catalog_id=None,
            plan_block_id=None,
        )

    with pytest.raises(
        ValueError, match="exactly one of catalog_id or plan_block_id is required"
    ):
        domain.StudySession(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=NOW,
            mode=domain.StudySessionMode.OPEN_ENDED,
            catalog_id=catalog_id,
            plan_block_id=plan_block_id,
        )

    direct_session = domain.StudySession(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
        mode=domain.StudySessionMode.OPEN_ENDED,
        catalog_id=catalog_id,
        plan_block_id=None,
    )
    assert direct_session.catalog_id == catalog_id
    assert direct_session.plan_block_id is None

    planned_session = domain.StudySession(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
        mode=domain.StudySessionMode.OPEN_ENDED,
        catalog_id=None,
        plan_block_id=plan_block_id,
    )
    assert planned_session.catalog_id is None
    assert planned_session.plan_block_id == plan_block_id

    with pytest.raises(
        ValueError, match="exactly one of catalog_id or plan_block_id is required"
    ):
        domain.StudySession.rehydrate(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=NOW,
            mode=domain.StudySessionMode.OPEN_ENDED,
            planned_duration_minutes=None,
            status=domain.StudySessionStatus.ACTIVE,
            completed_at=None,
            staled_at=None,
            catalog_id=None,
            plan_block_id=None,
        )

    with pytest.raises(
        ValueError, match="exactly one of catalog_id or plan_block_id is required"
    ):
        domain.StudySession.rehydrate(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=NOW,
            mode=domain.StudySessionMode.OPEN_ENDED,
            planned_duration_minutes=None,
            status=domain.StudySessionStatus.ACTIVE,
            completed_at=None,
            staled_at=None,
            catalog_id=catalog_id,
            plan_block_id=plan_block_id,
        )

    rehydrated_planned = domain.StudySession.rehydrate(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
        mode=domain.StudySessionMode.OPEN_ENDED,
        planned_duration_minutes=None,
        status=domain.StudySessionStatus.ACTIVE,
        completed_at=None,
        staled_at=None,
        catalog_id=None,
        plan_block_id=plan_block_id,
    )
    assert rehydrated_planned.catalog_id is None
    assert rehydrated_planned.plan_block_id == plan_block_id


def test_room_actions_cannot_precede_creation_or_request() -> None:
    aggregate = room(policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED)
    applicant = uid()
    request_id = domain.JoinRequestId(uuid4())
    aggregate.request_join(
        request_id=request_id,
        user_id=applicant,
        at=NOW + timedelta(minutes=2),
    )

    with pytest.raises(ValueError, match="decision cannot precede"):
        aggregate.accept_join_request(
            request_id=request_id,
            decided_by=aggregate.owner_id,
            at=NOW + timedelta(minutes=1),
        )
    with pytest.raises(ValueError, match="cannot precede creation"):
        aggregate.archive(archived_by=aggregate.owner_id, at=NOW - timedelta(seconds=1))


def test_owner_updates_configuration_and_records_versioned_fact() -> None:
    owner = uid()
    aggregate = room(owner=owner, capacity=None)
    aggregate.collect_events()

    changed = aggregate.update_configuration(
        updated_by=owner,
        name="  Better room  ",
        image="  better-image  ",
        description="A safe description",
        visibility=domain.RoomVisibility.HIDDEN,
        join_policy=domain.RoomJoinPolicy.APPROVAL_REQUIRED,
        capacity=2,
        at=NOW + timedelta(minutes=1),
    )

    assert changed is True
    assert aggregate.name == "Better room"
    assert aggregate.image == "better-image"
    assert aggregate.description == "A safe description"
    assert aggregate.configuration_version == 2
    event = aggregate.events[-1]
    assert isinstance(event, domain.StudyRoomConfigurationUpdated)
    assert event.configuration_version == 2


def test_configuration_noop_does_not_increment_revision_or_record_event() -> None:
    aggregate = room(capacity=None)
    aggregate.collect_events()

    changed = aggregate.update_configuration(
        updated_by=aggregate.owner_id,
        name=aggregate.name,
        image=aggregate.image,
        description=aggregate.description,
        visibility=aggregate.visibility,
        join_policy=aggregate.join_policy,
        capacity=aggregate.capacity,
        at=NOW + timedelta(minutes=1),
    )

    assert changed is False
    assert aggregate.configuration_version == 1
    assert aggregate.events == []


def test_capacity_cannot_be_lowered_below_active_membership() -> None:
    aggregate = room(capacity=None)
    aggregate.join_open(user_id=uid(), at=NOW + timedelta(minutes=1))

    with pytest.raises(domain.RoomCapacityBelowMembership):
        aggregate.update_configuration(
            updated_by=aggregate.owner_id,
            name=aggregate.name,
            image=aggregate.image,
            description=aggregate.description,
            visibility=aggregate.visibility,
            join_policy=aggregate.join_policy,
            capacity=1,
            at=NOW + timedelta(minutes=2),
        )


def test_non_moderator_cannot_edit_or_remove_members() -> None:
    owner = uid()
    admin = uid()
    member = uid()
    aggregate = room(owner=owner)
    aggregate.join_open(user_id=admin, at=NOW + timedelta(minutes=1))
    aggregate.assign_admin(
        user_id=admin, assigned_by=owner, at=NOW + timedelta(minutes=2)
    )
    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=3))

    with pytest.raises(domain.RoomOwnerRequired):
        aggregate.update_configuration(
            updated_by=member,
            name="Changed",
            image=aggregate.image,
            description=None,
            visibility=aggregate.visibility,
            join_policy=aggregate.join_policy,
            capacity=aggregate.capacity,
            at=NOW + timedelta(minutes=4),
        )
    with pytest.raises(domain.RoomModeratorRequired):
        aggregate.remove_member(
            user_id=member, removed_by=member, at=NOW + timedelta(minutes=4)
        )


def test_admin_can_remove_member_but_not_owner_or_peer_admin() -> None:
    owner = uid()
    admin = uid()
    peer_admin = uid()
    member = uid()
    aggregate = room(owner=owner, capacity=5)
    for index, user_id in enumerate((admin, peer_admin, member), start=1):
        aggregate.join_open(user_id=user_id, at=NOW + timedelta(minutes=index))
    aggregate.assign_admin(
        user_id=admin, assigned_by=owner, at=NOW + timedelta(minutes=4)
    )
    aggregate.assign_admin(
        user_id=peer_admin, assigned_by=owner, at=NOW + timedelta(minutes=5)
    )

    with pytest.raises(domain.MemberRemovalNotAllowed):
        aggregate.remove_member(
            user_id=owner, removed_by=admin, at=NOW + timedelta(minutes=6)
        )
    with pytest.raises(domain.MemberRemovalNotAllowed):
        aggregate.remove_member(
            user_id=peer_admin, removed_by=admin, at=NOW + timedelta(minutes=6)
        )
    with pytest.raises(domain.MemberRemovalNotAllowed):
        aggregate.remove_member(
            user_id=admin, removed_by=admin, at=NOW + timedelta(minutes=6)
        )

    aggregate.remove_member(
        user_id=member, removed_by=admin, at=NOW + timedelta(minutes=6)
    )
    event = aggregate.events[-1]
    assert isinstance(event, domain.UserRemovedFromStudyRoom)
    assert event.owner_id == owner
    assert event.removed_by == admin


def test_owner_removes_member_and_preserves_ended_membership() -> None:
    owner = uid()
    aggregate = room(owner=owner)
    member = uid()
    aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=1))
    aggregate.collect_events()

    aggregate.remove_member(
        user_id=member, removed_by=owner, at=NOW + timedelta(minutes=2)
    )

    membership = next(item for item in aggregate.memberships if item.user_id == member)
    assert membership.status is domain.MembershipStatus.LEFT
    assert membership.left_at == NOW + timedelta(minutes=2)
    assert isinstance(aggregate.events[-1], domain.UserRemovedFromStudyRoom)
    event = aggregate.events[-1]
    assert isinstance(event, domain.UserRemovedFromStudyRoom)
    assert event.owner_id == owner
    assert event.removed_by == owner


def test_archived_room_configuration_is_immutable() -> None:
    aggregate = room()
    aggregate.archive(archived_by=aggregate.owner_id, at=NOW + timedelta(minutes=1))

    with pytest.raises(domain.RoomNotActive):
        aggregate.update_configuration(
            updated_by=aggregate.owner_id,
            name="Changed",
            image=aggregate.image,
            description=None,
            visibility=aggregate.visibility,
            join_policy=aggregate.join_policy,
            capacity=aggregate.capacity,
            at=NOW + timedelta(minutes=2),
        )


def test_session_reflection_validates_lesson_subject_relationships() -> None:
    reflection = domain.SessionReflection(
        reflection_id=domain.ReflectionId(uuid4()),
        session_id=domain.SessionId(uuid4()),
        user_id=uid(),
        lesson_key=domain.LessonKey.MATHEMATICS,
        subject_keys=frozenset(
            {domain.SubjectKey.CALCULUS, domain.SubjectKey.INTEGRAL}
        ),
        custom_lesson=None,
        question_key=domain.ReflectionQuestionKey.MOOD_AFTER_STUDY,
        created_at=NOW,
    )

    assert reflection.lesson_context == "mathematics"
    with pytest.raises(domain.InvalidSessionReflection):
        domain.SessionReflection(
            reflection_id=domain.ReflectionId(uuid4()),
            session_id=domain.SessionId(uuid4()),
            user_id=uid(),
            lesson_key=domain.LessonKey.MATHEMATICS,
            subject_keys=frozenset({domain.SubjectKey.GENETICS}),
            custom_lesson=None,
            question_key=domain.ReflectionQuestionKey.MOOD_AFTER_STUDY,
            created_at=NOW,
        )


def test_other_lesson_requires_text_and_rejects_fixed_subjects() -> None:
    reflection = domain.SessionReflection(
        reflection_id=domain.ReflectionId(uuid4()),
        session_id=domain.SessionId(uuid4()),
        user_id=uid(),
        lesson_key=domain.LessonKey.OTHER,
        subject_keys=frozenset(),
        custom_lesson="  Civil engineering  ",
        question_key=domain.ReflectionQuestionKey.ENERGY_AFTER_STUDY,
        created_at=NOW,
    )

    assert reflection.custom_lesson == "Civil engineering"
    assert reflection.lesson_context == "other:civil engineering"
    with pytest.raises(domain.InvalidSessionReflection):
        domain.SessionReflection(
            reflection_id=domain.ReflectionId(uuid4()),
            session_id=domain.SessionId(uuid4()),
            user_id=uid(),
            lesson_key=domain.LessonKey.OTHER,
            subject_keys=frozenset({domain.SubjectKey.DESIGN}),
            custom_lesson="Civil engineering",
            question_key=domain.ReflectionQuestionKey.ENERGY_AFTER_STUDY,
            created_at=NOW,
        )


def test_reflection_answer_is_question_specific_and_immutable() -> None:
    reflection = domain.SessionReflection(
        reflection_id=domain.ReflectionId(uuid4()),
        session_id=domain.SessionId(uuid4()),
        user_id=uid(),
        lesson_key=domain.LessonKey.PHYSICS,
        subject_keys=frozenset({domain.SubjectKey.MECHANICS}),
        custom_lesson=None,
        question_key=domain.ReflectionQuestionKey.ENERGY_AFTER_STUDY,
        created_at=NOW,
    )

    with pytest.raises(domain.InvalidSessionReflection):
        reflection.answer(answer_key="very_high", at=NOW + timedelta(minutes=1))

    reflection.answer(answer_key="energized", at=NOW + timedelta(minutes=1))
    reflection.answer(answer_key="energized", at=NOW + timedelta(minutes=2))
    assert reflection.answer_key == "energized"
    assert reflection.answered_at == NOW + timedelta(minutes=1)

    with pytest.raises(domain.SessionReflectionAlreadyAnswered):
        reflection.answer(answer_key="tired", at=NOW + timedelta(minutes=2))


class _DummyStudentProfile:
    def __init__(self, user_id: domain.UserId) -> None:
        self.user_id = user_id
        self.first_name = "Ali"
        self.last_name = "Rezaei"
        self.curriculum_id = uuid4()
        self.updated_at = NOW


class _DummyStudentLookup:
    def __init__(self, valid_students: set[domain.UserId]) -> None:
        self._valid_students = valid_students

    async def get_active_student_profile(
        self, session: Any, user_id: UUID
    ) -> _DummyStudentProfile | None:
        if domain.UserId(user_id) in self._valid_students:
            return _DummyStudentProfile(domain.UserId(user_id))
        return None


class _DummyAsyncSession:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        pass


def _dummy_session_maker() -> _DummyAsyncSession:
    return _DummyAsyncSession()


class _DummyStudyReadRepo:
    def __init__(
        self,
        daily_projections: list[DailyStudyStatisticProjection] | None = None,
        monthly_projections: list[MonthlyStudyStatisticProjection] | None = None,
    ) -> None:
        self.daily_projections = daily_projections or []
        self.monthly_projections = monthly_projections or []
        self.captured_daily_args: dict[str, Any] = {}
        self.captured_monthly_args: dict[str, Any] = {}

    async def get_daily_study_statistics(
        self,
        session: Any,
        *,
        user_id: domain.UserId,
        started_at_from: datetime,
        started_at_to: datetime,
        timezone_name: str = "Asia/Tehran",
    ) -> list[DailyStudyStatisticProjection]:
        self.captured_daily_args = {
            "user_id": user_id,
            "started_at_from": started_at_from,
            "started_at_to": started_at_to,
        }
        return self.daily_projections

    async def get_monthly_study_statistics(
        self,
        session: Any,
        *,
        user_id: domain.UserId,
        started_at_from: datetime,
        started_at_to: datetime,
        timezone_name: str = "Asia/Tehran",
    ) -> list[MonthlyStudyStatisticProjection]:
        self.captured_monthly_args = {
            "user_id": user_id,
            "started_at_from": started_at_from,
            "started_at_to": started_at_to,
        }
        return self.monthly_projections


def test_study_statistics_models_and_enums() -> None:
    assert application.StudyStatisticsPeriod.WEEKLY.value == "weekly"
    assert application.StudyStatisticsPeriod.MONTHLY.value == "monthly"

    daily_item = application.DailyStudyStatistic(
        date=date(2026, 10, 22), study_minutes=45
    )
    assert daily_item.study_minutes == 45
    weekly_view = application.WeeklyStudyStatisticsView(
        total_minutes=45, items=[daily_item]
    )
    assert weekly_view.total_minutes == 45
    assert weekly_view.period is application.StudyStatisticsPeriod.WEEKLY

    monthly_item = application.MonthlyStudyStatistic(
        year=2026, month=10, study_minutes=120
    )
    assert monthly_item.study_minutes == 120
    monthly_view = application.MonthlyStudyStatisticsView(
        total_minutes=120, items=[monthly_item]
    )
    assert monthly_view.total_minutes == 120
    assert monthly_view.period is application.StudyStatisticsPeriod.MONTHLY


@pytest.mark.anyio
async def test_study_query_service_statistics_authorization() -> None:
    student_id = uid()
    student_actor = application.ActorContext(
        user_id=student_id, is_platform_admin=False, is_student=True, is_counselor=False
    )
    counselor_actor = application.ActorContext(
        user_id=uid(), is_platform_admin=False, is_student=False, is_counselor=True
    )
    admin_actor = application.ActorContext(
        user_id=uid(), is_platform_admin=True, is_student=False, is_counselor=False
    )

    query_service = application.StudyQueryService(
        room_repo=Any,  # ty: ignore[invalid-argument-type]
        read_repo=_DummyStudyReadRepo(),  # ty: ignore[invalid-argument-type]
        session_maker=_dummy_session_maker,  # ty: ignore[invalid-argument-type]
        max_open_session_minutes=180,
        timer_grace_minutes=10,
        student_lookup=_DummyStudentLookup({student_id}),  # ty: ignore[invalid-argument-type]
    )

    with pytest.raises(application.StudyAccessDenied):
        await query_service.get_study_statistics(
            counselor_actor, period=application.StudyStatisticsPeriod.WEEKLY
        )

    with pytest.raises(application.StudyAccessDenied):
        await query_service.get_study_statistics(
            admin_actor, period=application.StudyStatisticsPeriod.MONTHLY
        )

    result = await query_service.get_study_statistics(
        student_actor, period=application.StudyStatisticsPeriod.WEEKLY
    )
    assert isinstance(result, application.WeeklyStudyStatisticsView)
    assert len(result.items) == 7


@pytest.mark.anyio
async def test_study_query_service_student_statistics_validation() -> None:
    student_id = uid()
    non_student_id = uid()

    query_service = application.StudyQueryService(
        room_repo=Any,  # ty: ignore[invalid-argument-type]
        read_repo=_DummyStudyReadRepo(),  # ty: ignore[invalid-argument-type]
        session_maker=_dummy_session_maker,  # ty: ignore[invalid-argument-type]
        max_open_session_minutes=180,
        timer_grace_minutes=10,
        student_lookup=_DummyStudentLookup({student_id}),  # ty: ignore[invalid-argument-type]
    )

    with pytest.raises(application.StudyStudentNotFound):
        await query_service.get_student_study_statistics(
            student_id=non_student_id,
            period=application.StudyStatisticsPeriod.WEEKLY,
        )

    result = await query_service.get_student_study_statistics(
        student_id=student_id,
        period=application.StudyStatisticsPeriod.WEEKLY,
    )
    assert isinstance(result, application.WeeklyStudyStatisticsView)


@pytest.mark.anyio
async def test_study_query_service_weekly_statistics_aggregation() -> None:
    student_id = uid()
    student_actor = application.ActorContext(
        user_id=student_id, is_platform_admin=False, is_student=True, is_counselor=False
    )
    # 2026-10-22 14:00 UTC -> 17:30 Tehran time on 2026-10-22
    fixed_now = datetime(2026, 10, 22, 14, 0, tzinfo=UTC)
    read_repo = _DummyStudyReadRepo(
        daily_projections=[
            DailyStudyStatisticProjection(
                study_date=date(2026, 10, 22), total_minutes=90
            ),
            DailyStudyStatisticProjection(
                study_date=date(2026, 10, 20), total_minutes=60
            ),
            DailyStudyStatisticProjection(
                study_date=date(2026, 10, 16), total_minutes=30
            ),
        ]
    )

    query_service = application.StudyQueryService(
        room_repo=Any,  # ty: ignore[invalid-argument-type]
        read_repo=read_repo,  # ty: ignore[invalid-argument-type]
        session_maker=_dummy_session_maker,  # ty: ignore[invalid-argument-type]
        max_open_session_minutes=180,
        timer_grace_minutes=10,
        student_lookup=_DummyStudentLookup({student_id}),  # ty: ignore[invalid-argument-type]
        clock=lambda: fixed_now,
    )

    view = await query_service.get_study_statistics(
        student_actor, period=application.StudyStatisticsPeriod.WEEKLY
    )
    assert isinstance(view, application.WeeklyStudyStatisticsView)
    assert view.total_minutes == 180
    assert len(view.items) == 7

    expected_dates = [date(2026, 10, 16) + timedelta(days=i) for i in range(7)]
    assert [item.date for item in view.items] == expected_dates
    assert [item.study_minutes for item in view.items] == [30, 0, 0, 0, 60, 0, 90]


@pytest.mark.anyio
async def test_study_query_service_monthly_statistics_aggregation_with_year_rollover() -> (
    None
):
    student_id = uid()
    student_actor = application.ActorContext(
        user_id=student_id, is_platform_admin=False, is_student=True, is_counselor=False
    )
    # 2026-02-15 10:00 UTC -> 2026-02-15 in Tehran
    # Previous 3 months + current = Nov 2025, Dec 2025, Jan 2026, Feb 2026
    fixed_now = datetime(2026, 2, 15, 10, 0, tzinfo=UTC)
    read_repo = _DummyStudyReadRepo(
        monthly_projections=[
            MonthlyStudyStatisticProjection(
                study_year=2025, study_month=11, total_minutes=100
            ),
            MonthlyStudyStatisticProjection(
                study_year=2026, study_month=1, total_minutes=250
            ),
            MonthlyStudyStatisticProjection(
                study_year=2026, study_month=2, total_minutes=50
            ),
        ]
    )

    query_service = application.StudyQueryService(
        room_repo=Any,  # ty: ignore[invalid-argument-type]
        read_repo=read_repo,  # ty: ignore[invalid-argument-type]
        session_maker=_dummy_session_maker,  # ty: ignore[invalid-argument-type]
        max_open_session_minutes=180,
        timer_grace_minutes=10,
        student_lookup=_DummyStudentLookup({student_id}),  # ty: ignore[invalid-argument-type]
        clock=lambda: fixed_now,
    )

    view = await query_service.get_study_statistics(
        student_actor, period=application.StudyStatisticsPeriod.MONTHLY
    )
    assert isinstance(view, application.MonthlyStudyStatisticsView)
    assert view.total_minutes == 400
    assert len(view.items) == 4

    assert [(item.year, item.month) for item in view.items] == [
        (2025, 11),
        (2025, 12),
        (2026, 1),
        (2026, 2),
    ]
    assert [item.study_minutes for item in view.items] == [100, 0, 250, 50]
