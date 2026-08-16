from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.modules.study import domain

NOW = datetime.now(tz=UTC)


def uid() -> domain.UserId:
    return domain.UserId(uuid4())


def rid() -> domain.RoomId:
    return domain.RoomId(uuid4())


def room(
    *,
    owner: domain.UserId | None = None,
    capacity: int = 3,
    visibility: domain.RoomVisibility = domain.RoomVisibility.VISIBLE,
    policy: domain.RoomJoinPolicy = domain.RoomJoinPolicy.OPEN,
    closes_at: datetime | None = None,
) -> domain.StudyRoom:
    return domain.StudyRoom(
        room_id=rid(),
        owner_id=owner or uid(),
        name="Any name",
        visibility=visibility,
        join_policy=policy,
        capacity=capacity,
        invitation_code="constant-code",
        created_at=NOW,
        closes_at=closes_at,
    )


def test_room_creation_makes_owner_and_records_events() -> None:
    owner = uid()
    aggregate = room(owner=owner)

    assert aggregate.owner_id == owner
    assert aggregate.active_member_count == 1
    assert aggregate.memberships[0].role is domain.MembershipRole.OWNER
    assert [type(event).__name__ for event in aggregate.events] == [
        "StudyRoomCreated",
        "RoomInvitationCodeCreated",
    ]


def test_hidden_open_room_requires_code_and_admits_immediately() -> None:
    aggregate = room(visibility=domain.RoomVisibility.HIDDEN)
    aggregate.collect_events()
    member = uid()

    with pytest.raises(domain.InvitationCodeRequired):
        aggregate.join_open(user_id=member, at=NOW + timedelta(minutes=1))

    aggregate.join_open(
        user_id=member, at=NOW + timedelta(minutes=1), invitation_code="constant-code"
    )
    assert aggregate.active_membership(member)
    assert isinstance(aggregate.events[-1], domain.UserJoinedStudyRoom)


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

    with pytest.raises(domain.JoinApprovalNotAllowed):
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


def test_closed_room_blocks_admission_and_sessions_without_changing_status() -> None:
    aggregate = room(closes_at=NOW + timedelta(hours=1))
    later = NOW + timedelta(hours=2)

    with pytest.raises(Exception):  # noqa
        aggregate.join_open(user_id=uid(), at=later)

    with pytest.raises(domain.SessionNotAllowed):
        aggregate.assert_session_can_start(user_id=aggregate.owner_id, at=later)

    assert aggregate.status is domain.RoomStatus.ACTIVE


def test_session_is_terminal_and_global_policy_rejects_second_active_session() -> None:
    session = domain.StudySession(
        session_id=domain.SessionId(uuid4()),
        room_id=rid(),
        user_id=uid(),
        started_at=NOW,
    )

    with pytest.raises(domain.SessionNotAllowed):
        domain.ActiveSessionPolicy.ensure_can_start(session)

    session.complete(at=NOW + timedelta(hours=1))

    assert session.status is domain.StudySessionStatus.COMPLETED

    domain.ActiveSessionPolicy.ensure_can_start(session)
    with pytest.raises(domain.SessionAlreadyCompleted):
        session.complete(at=NOW + timedelta(hours=2))


def test_contribution_target_prefers_latest_session_in_active_membership() -> None:
    user, room_a, room_b = uid(), rid(), rid()
    memberships = [
        domain.ActiveMembershipSnapshot(room_a, user, NOW),
        domain.ActiveMembershipSnapshot(room_b, user, NOW + timedelta(days=1)),
    ]

    sessions = [domain.SessionSnapshot(room_a, user, NOW + timedelta(days=2))]

    contribution_target = domain.ContributionTargetResolver.resolve(
        user_id=user, memberships=memberships, sessions=sessions
    )

    assert contribution_target
    assert contribution_target and contribution_target.room_id == room_a


def test_contribution_target_falls_back_to_latest_membership_or_none() -> None:
    user, room_a, room_b = uid(), rid(), rid()

    memberships = [
        domain.ActiveMembershipSnapshot(room_a, user, NOW),
        domain.ActiveMembershipSnapshot(room_b, user, NOW + timedelta(days=1)),
    ]

    contribution_target = domain.ContributionTargetResolver.resolve(
        user_id=user, memberships=memberships, sessions=[]
    )

    assert contribution_target
    assert contribution_target.room_id == room_b

    assert (
        domain.ContributionTargetResolver.resolve(
            user_id=user, memberships=[], sessions=[]
        )
        is None
    )


def test_progression_records_once_and_crosses_multiple_levels() -> None:
    progression = domain.RoomProgression(room_id=rid())
    transaction = domain.XPTransactionId(uuid4())

    requirements = [
        domain.RoomLevelRequirement(1, 0),
        domain.RoomLevelRequirement(2, 100),
        domain.RoomLevelRequirement(3, 250),
    ]

    added = progression.add_contribution(
        contribution_id=domain.ContributionId(uuid4()),
        user_id=uid(),
        xp_transaction_id=transaction,
        amount=300,
        occurred_at=NOW,
        requirements=requirements,
    )

    assert added is True
    assert progression.total_contribution_xp == 300
    assert progression.current_level == 3
    assert [type(e).__name__ for e in progression.events] == [
        "RoomContributionAdded",
        "RoomLeveledUp",
        "RoomLeveledUp",
    ]

    duplicate = progression.add_contribution(
        contribution_id=domain.ContributionId(uuid4()),
        user_id=uid(),
        xp_transaction_id=transaction,
        amount=300,
        occurred_at=NOW,
        requirements=requirements,
    )
    assert duplicate is False
    assert progression.total_contribution_xp == 300


def test_rehydrated_room_does_not_record_creation_events() -> None:
    owner = uid()
    aggregate = room(owner=owner)

    restored = domain.StudyRoom.rehydrate(
        room_id=aggregate.room_id,
        owner_id=owner,
        name=aggregate.name,
        description=aggregate.description,
        visibility=aggregate.visibility,
        join_policy=aggregate.join_policy,
        capacity=aggregate.capacity,
        invitation_code=aggregate.invitation_code,
        category_ids=aggregate.category_ids,
        created_at=aggregate.created_at,
        closes_at=aggregate.closes_at,
        status=aggregate.status,
        archived_at=aggregate.archived_at,
        deleted_at=aggregate.deleted_at,
        deleted_by=aggregate.deleted_by,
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


def test_contribution_target_uses_facts_at_xp_occurrence_time() -> None:
    user, earlier_room, future_room = uid(), rid(), rid()
    xp_time = NOW + timedelta(hours=1)
    memberships = [
        domain.ActiveMembershipSnapshot(earlier_room, user, NOW),
        domain.ActiveMembershipSnapshot(future_room, user, NOW + timedelta(hours=2)),
    ]
    sessions = [
        domain.SessionSnapshot(earlier_room, user, NOW + timedelta(minutes=10)),
        domain.SessionSnapshot(future_room, user, NOW + timedelta(hours=3)),
    ]

    target = domain.ContributionTargetResolver.resolve(
        user_id=user,
        memberships=memberships,
        sessions=sessions,
        occurred_at=xp_time,
    )

    assert target is not None
    assert target.room_id == earlier_room


def test_study_timestamps_must_be_utc() -> None:
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        domain.StudySession(
            session_id=domain.SessionId(uuid4()),
            room_id=rid(),
            user_id=uid(),
            started_at=datetime.now(),
        )
