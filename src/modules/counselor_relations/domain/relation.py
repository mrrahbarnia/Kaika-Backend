from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto
from uuid import UUID

from src.shared.const import AggregateRoot

from . import errors, events
from .types import CounselorId, InvitationId, StudentId


class InvitationStatus(StrEnum):
    PENDING = auto()
    ACCEPTED = auto()
    REJECTED = auto()
    CANCELLED = auto()
    DISCONNECTED = auto()


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise errors.InvalidCounselorRelation(
            "counselor relation timestamps must be timezone-aware UTC"
        )


@dataclass
class StudentInvitation:
    invitation_id: InvitationId
    counselor_id: CounselorId
    student_id: StudentId
    status: InvitationStatus
    created_at: datetime
    decided_at: datetime | None = None


class StudentCounselorRelation(AggregateRoot):
    def __init__(self, *, student_id: StudentId, created_at: datetime) -> None:
        super().__init__()
        _validate_utc(created_at)
        self.student_id = student_id
        self.assigned_counselor_id: CounselorId | None = None
        self.assigned_at: datetime | None = None
        self.created_at = created_at
        self.updated_at = created_at
        self.invitations: list[StudentInvitation] = []

    @classmethod
    def rehydrate(
        cls,
        *,
        student_id: StudentId,
        assigned_counselor_id: CounselorId | None,
        assigned_at: datetime | None,
        created_at: datetime,
        updated_at: datetime,
        invitations: list[StudentInvitation],
    ) -> "StudentCounselorRelation":
        _validate_utc(created_at)
        _validate_utc(updated_at)
        if assigned_at is not None:
            _validate_utc(assigned_at)

        if updated_at < created_at:
            raise errors.InvalidCounselorRelation(
                "updated_at cannot precede created_at"
            )

        if (assigned_counselor_id is None) is not (assigned_at is None):
            raise errors.InvalidCounselorRelation("assignment state is incomplete")

        for invitation in invitations:
            _validate_utc(invitation.created_at)

            if invitation.decided_at is not None:
                _validate_utc(invitation.decided_at)

            if invitation.student_id != student_id:
                raise errors.InvalidCounselorRelation(
                    "invitation belongs to another student"
                )

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.student_id = student_id
        instance.assigned_counselor_id = assigned_counselor_id
        instance.assigned_at = assigned_at
        instance.created_at = created_at
        instance.updated_at = updated_at
        instance.invitations = invitations
        return instance

    def invite_counselor(
        self,
        *,
        invitation_id: InvitationId,
        counselor_id: CounselorId,
        at: datetime,
        max_pending_invitations: int = 5,
    ) -> StudentInvitation:
        _validate_utc(at)
        if at < self.created_at:
            raise errors.InvalidCounselorRelation(
                "invitation cannot precede relation creation"
            )

        if self.assigned_counselor_id is not None:
            raise errors.StudentAlreadyAssigned()

        if any(
            invitation.counselor_id == counselor_id
            and invitation.status is InvitationStatus.PENDING
            for invitation in self.invitations
        ):
            raise errors.PendingInvitationAlreadyExists()

        pending_count = sum(
            1
            for invitation in self.invitations
            if invitation.status is InvitationStatus.PENDING
        )
        if pending_count >= max_pending_invitations:
            raise errors.MaxPendingInvitationsReached()

        invitation = StudentInvitation(
            invitation_id=invitation_id,
            counselor_id=counselor_id,
            student_id=self.student_id,
            status=InvitationStatus.PENDING,
            created_at=at,
        )
        self.invitations.append(invitation)
        self.updated_at = at
        self._record(
            events.StudentInvitedCounselor(
                invitation_id=invitation_id,
                counselor_id=counselor_id,
                student_id=self.student_id,
                occurred_at=at,
            )
        )

        return invitation

    def accept_student_invitation(
        self, *, invitation_id: InvitationId, at: datetime
    ) -> None:
        invitation = self._pending_invitation(invitation_id)
        self._validate_decision_time(invitation, at)
        if self.assigned_counselor_id is not None:
            raise errors.StudentAlreadyAssigned()

        invitation.status = InvitationStatus.ACCEPTED
        invitation.decided_at = at
        self.assigned_counselor_id = invitation.counselor_id
        self.assigned_at = at
        self.updated_at = at
        self._record(
            events.StudentInvitationAccepted(
                invitation_id=invitation.invitation_id,
                counselor_id=invitation.counselor_id,
                student_id=self.student_id,
                occurred_at=at,
            )
        )

        for competing in self.invitations:
            if competing.status is not InvitationStatus.PENDING:
                continue

            competing.status = InvitationStatus.CANCELLED
            competing.decided_at = at
            self._record(
                events.StudentInvitationCancelled(
                    invitation_id=competing.invitation_id,
                    counselor_id=competing.counselor_id,
                    student_id=self.student_id,
                    occurred_at=at,
                )
            )

    def reject_student_invitation(
        self, *, invitation_id: InvitationId, at: datetime
    ) -> None:
        invitation = self._pending_invitation(invitation_id)
        self._validate_decision_time(invitation, at)
        invitation.status = InvitationStatus.REJECTED
        invitation.decided_at = at
        self.updated_at = at
        self._record(
            events.StudentInvitationRejected(
                invitation_id=invitation.invitation_id,
                counselor_id=invitation.counselor_id,
                student_id=self.student_id,
                occurred_at=at,
            )
        )

    def cancel_student_invitation(
        self, *, invitation_id: InvitationId, at: datetime
    ) -> None:
        invitation = self._pending_invitation(invitation_id)
        self._validate_decision_time(invitation, at)
        invitation.status = InvitationStatus.CANCELLED
        invitation.decided_at = at
        self.updated_at = at
        self._record(
            events.StudentInvitationCancelled(
                invitation_id=invitation.invitation_id,
                counselor_id=invitation.counselor_id,
                student_id=self.student_id,
                occurred_at=at,
            )
        )

    def disconnect_counselor(
        self, *, actor_id: UUID, at: datetime
    ) -> StudentInvitation:
        _validate_utc(at)
        if self.assigned_counselor_id is None:
            raise errors.StudentNotAssigned()

        counselor_id = self.assigned_counselor_id
        invitation = next(
            (
                item
                for item in self.invitations
                if item.counselor_id == counselor_id
                and item.status is InvitationStatus.ACCEPTED
            ),
            None,
        )
        if invitation is None:
            raise errors.InvitationNotFound()

        invitation.status = InvitationStatus.DISCONNECTED
        invitation.decided_at = at
        self.assigned_counselor_id = None
        self.assigned_at = None
        self.updated_at = at
        self._record(
            events.CounselorRelationDisconnected(
                invitation_id=invitation.invitation_id,
                counselor_id=counselor_id,
                student_id=self.student_id,
                disconnected_by=actor_id,
                occurred_at=at,
            )
        )

        return invitation

    def _pending_invitation(self, invitation_id: InvitationId) -> StudentInvitation:
        invitation = next(
            (
                candidate
                for candidate in self.invitations
                if candidate.invitation_id == invitation_id
            ),
            None,
        )
        if invitation is None:
            raise errors.InvitationNotFound()

        if invitation.status is not InvitationStatus.PENDING:
            raise errors.InvitationDecisionNotAllowed()

        return invitation

    @staticmethod
    def _validate_decision_time(invitation: StudentInvitation, at: datetime) -> None:
        _validate_utc(at)
        if at < invitation.created_at:
            raise errors.InvalidCounselorRelation(
                "decision cannot precede invitation creation"
            )
