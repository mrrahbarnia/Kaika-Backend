from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.modules.counselor_relations import domain

NOW = datetime.now(UTC)


def sid() -> domain.StudentId:
    return domain.StudentId(uuid4())


def cid() -> domain.CounselorId:
    return domain.CounselorId(uuid4())


def iid() -> domain.InvitationId:
    return domain.InvitationId(uuid4())


def relation() -> domain.StudentCounselorRelation:
    return domain.StudentCounselorRelation(student_id=sid(), created_at=NOW)


def test_inviting_records_pending_invitation_and_event() -> None:
    aggregate = relation()
    counselor_id = cid()
    invitation_id = iid()

    invitation = aggregate.invite_counselor(
        invitation_id=invitation_id,
        counselor_id=counselor_id,
        at=NOW + timedelta(minutes=1),
    )

    assert invitation.status is domain.InvitationStatus.PENDING
    assert invitation.student_id == aggregate.student_id
    assert isinstance(aggregate.events[-1], domain.StudentInvitedCounselor)


def test_duplicate_pending_invitation_is_rejected() -> None:
    aggregate = relation()
    counselor_id = cid()
    aggregate.invite_counselor(
        invitation_id=iid(),
        counselor_id=counselor_id,
        at=NOW + timedelta(minutes=1),
    )

    with pytest.raises(domain.PendingInvitationAlreadyExists):
        aggregate.invite_counselor(
            invitation_id=iid(),
            counselor_id=counselor_id,
            at=NOW + timedelta(minutes=2),
        )


def test_accept_assigns_one_counselor_and_cancels_competitors() -> None:
    aggregate = relation()
    accepted_id, cancelled_id = iid(), iid()
    accepted_counselor, cancelled_counselor = cid(), cid()
    aggregate.invite_counselor(
        invitation_id=accepted_id,
        counselor_id=accepted_counselor,
        at=NOW + timedelta(minutes=1),
    )
    aggregate.invite_counselor(
        invitation_id=cancelled_id,
        counselor_id=cancelled_counselor,
        at=NOW + timedelta(minutes=2),
    )
    aggregate.collect_events()

    decided_at = NOW + timedelta(minutes=3)
    aggregate.accept_student_invitation(
        invitation_id=accepted_id, at=decided_at
    )

    assert aggregate.assigned_counselor_id == accepted_counselor
    assert aggregate.assigned_at == decided_at
    statuses = {
        invitation.invitation_id: invitation.status
        for invitation in aggregate.invitations
    }
    assert statuses == {
        accepted_id: domain.InvitationStatus.ACCEPTED,
        cancelled_id: domain.InvitationStatus.CANCELLED,
    }
    assert [type(event) for event in aggregate.events] == [
        domain.StudentInvitationAccepted,
        domain.StudentInvitationCancelled,
    ]


def test_reject_is_terminal_and_allows_a_later_invitation() -> None:
    aggregate = relation()
    counselor_id = cid()
    first_id = iid()
    aggregate.invite_counselor(
        invitation_id=first_id,
        counselor_id=counselor_id,
        at=NOW + timedelta(minutes=1),
    )
    aggregate.collect_events()
    aggregate.reject_student_invitation(
        invitation_id=first_id, at=NOW + timedelta(minutes=2)
    )

    assert aggregate.invitations[0].status is domain.InvitationStatus.REJECTED
    assert isinstance(aggregate.events[-1], domain.StudentInvitationRejected)
    with pytest.raises(domain.InvitationDecisionNotAllowed):
        aggregate.accept_student_invitation(
            invitation_id=first_id, at=NOW + timedelta(minutes=3)
        )

    second = aggregate.invite_counselor(
        invitation_id=iid(),
        counselor_id=counselor_id,
        at=NOW + timedelta(minutes=4),
    )
    assert second.status is domain.InvitationStatus.PENDING


def test_assigned_student_cannot_be_invited_again() -> None:
    aggregate = relation()
    invitation_id = iid()
    aggregate.invite_counselor(
        invitation_id=invitation_id,
        counselor_id=cid(),
        at=NOW + timedelta(minutes=1),
    )
    aggregate.accept_student_invitation(
        invitation_id=invitation_id, at=NOW + timedelta(minutes=2)
    )

    with pytest.raises(domain.StudentAlreadyAssigned):
        aggregate.invite_counselor(
            invitation_id=iid(),
            counselor_id=cid(),
            at=NOW + timedelta(minutes=3),
        )


def test_naive_and_backdated_timestamps_are_rejected() -> None:
    with pytest.raises(domain.InvalidCounselorRelation):
        domain.StudentCounselorRelation(
            student_id=sid(), created_at=NOW.replace(tzinfo=None)
        )

    aggregate = relation()
    with pytest.raises(domain.InvalidCounselorRelation):
        aggregate.invite_counselor(
            invitation_id=iid(),
            counselor_id=cid(),
            at=NOW - timedelta(seconds=1),
        )


def test_cancel_pending_invitation_records_event_and_updates_status() -> None:
    aggregate = relation()
    counselor_id = cid()
    invitation_id = iid()
    aggregate.invite_counselor(
        invitation_id=invitation_id,
        counselor_id=counselor_id,
        at=NOW + timedelta(minutes=1),
    )
    aggregate.collect_events()

    cancel_at = NOW + timedelta(minutes=2)
    aggregate.cancel_student_invitation(
        invitation_id=invitation_id, at=cancel_at
    )

    assert aggregate.invitations[0].status is domain.InvitationStatus.CANCELLED
    assert aggregate.invitations[0].decided_at == cancel_at
    assert len(aggregate.events) == 1
    cancelled_event = aggregate.events[0]
    assert isinstance(cancelled_event, domain.StudentInvitationCancelled)
    assert cancelled_event.invitation_id == invitation_id
    assert cancelled_event.counselor_id == counselor_id
    assert cancelled_event.student_id == aggregate.student_id
    assert cancelled_event.occurred_at == cancel_at

    # Canceling again raises InvitationDecisionNotAllowed
    with pytest.raises(domain.InvitationDecisionNotAllowed):
        aggregate.cancel_student_invitation(
            invitation_id=invitation_id, at=cancel_at + timedelta(minutes=1)
        )


def test_cancel_nonexistent_invitation_raises_not_found() -> None:
    aggregate = relation()
    with pytest.raises(domain.InvitationNotFound):
        aggregate.cancel_student_invitation(
            invitation_id=iid(), at=NOW + timedelta(minutes=1)
        )
