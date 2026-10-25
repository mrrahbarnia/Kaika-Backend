from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.modules.identity.application import (
    ActiveStudentProfileLookup,
    CounselorInvitationRecipientLookup,
)

from .. import domain
from ..infra import CounselorRelationRepository
from . import errors
from .models import InvitationView, InviteCounselorCommand


def _now() -> datetime:
    return datetime.now(UTC)


def _view(invitation: domain.StudentInvitation) -> InvitationView:
    return InvitationView(
        invitation_id=invitation.invitation_id,
        counselor_id=invitation.counselor_id,
        student_id=invitation.student_id,
        status=invitation.status,
        created_at=invitation.created_at,
        decided_at=invitation.decided_at,
    )


class CounselorRelationService:
    def __init__(
        self,
        *,
        repo: CounselorRelationRepository,
        student_lookup: ActiveStudentProfileLookup,
        counselor_lookup: CounselorInvitationRecipientLookup,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        max_pending_invitations: int = 5,
    ) -> None:
        self._repo = repo
        self._student_lookup = student_lookup
        self._counselor_lookup = counselor_lookup
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._max_pending_invitations = max_pending_invitations

    async def invite(
        self,
        student_id: domain.StudentId,
        command: InviteCounselorCommand,
    ) -> InvitationView:
        created_at = _now()
        async with self._session_maker.begin() as session:
            student_profile = await self._student_lookup.get_active_student_profile(
                session, student_id
            )
            if student_profile is None:
                raise errors.StudentNotEligible()

            counselor_is_eligible = await self._counselor_lookup.is_eligible_recipient(
                session, command.counselor_id
            )
            if not counselor_is_eligible:
                raise errors.CounselorNotEligible()

            relation = await self._repo.get_or_create_locked(
                session,
                student_id=student_id,
                created_at=created_at,
            )
            await self._repo.add_student_profile(
                session,
                student_id=student_id,
                first_name=student_profile.first_name,
                last_name=student_profile.last_name,
                curriculum_id=domain.CurriculumId(student_profile.curriculum_id),
                identity_updated_at=student_profile.updated_at,
                at=created_at,
            )
            invitation = relation.invite_counselor(
                invitation_id=domain.InvitationId(uuid7()),
                counselor_id=command.counselor_id,
                at=created_at,
                max_pending_invitations=self._max_pending_invitations,
            )
            await self._repo.update(session, relation)
            await self._outbox_writer.write(
                session=session,
                events=relation.collect_events(),
                schema_version=1,
            )

        return _view(invitation)

    async def accept(
        self,
        counselor_id: domain.CounselorId,
        invitation_id: domain.InvitationId,
    ) -> InvitationView:
        return await self._decide(
            counselor_id=counselor_id,
            invitation_id=invitation_id,
            accept=True,
        )

    async def reject(
        self,
        counselor_id: domain.CounselorId,
        invitation_id: domain.InvitationId,
    ) -> InvitationView:
        return await self._decide(
            counselor_id=counselor_id,
            invitation_id=invitation_id,
            accept=False,
        )

    async def cancel(
        self,
        student_id: domain.StudentId,
        invitation_id: domain.InvitationId,
    ) -> InvitationView:
        cancelled_at = _now()
        async with self._session_maker.begin() as session:
            relation = await self._repo.get_locked_by_invitation(session, invitation_id)
            if relation is None:
                raise errors.StudentInvitationNotFound()

            invitation = next(
                item
                for item in relation.invitations
                if item.invitation_id == invitation_id
            )
            if invitation.student_id != student_id:
                raise errors.StudentInvitationNotFound()

            relation.cancel_student_invitation(
                invitation_id=invitation_id, at=cancelled_at
            )
            await self._repo.update(session, relation)
            await self._outbox_writer.write(
                session=session,
                events=relation.collect_events(),
                schema_version=1,
            )

        return _view(invitation)

    async def _decide(
        self,
        *,
        counselor_id: domain.CounselorId,
        invitation_id: domain.InvitationId,
        accept: bool,
    ) -> InvitationView:
        decided_at = _now()
        async with self._session_maker.begin() as session:
            relation = await self._repo.get_locked_by_invitation(session, invitation_id)
            if relation is None:
                raise errors.StudentInvitationNotFound()

            invitation = next(
                item
                for item in relation.invitations
                if item.invitation_id == invitation_id
            )
            if invitation.counselor_id != counselor_id:
                raise errors.CounselorRelationsAccessDenied()

            if accept:
                relation.accept_student_invitation(
                    invitation_id=invitation_id, at=decided_at
                )
            else:
                relation.reject_student_invitation(
                    invitation_id=invitation_id, at=decided_at
                )
            await self._repo.update(session, relation)
            await self._outbox_writer.write(
                session=session,
                events=relation.collect_events(),
                schema_version=1,
            )

        return _view(invitation)

    async def disconnect_by_student(self, student_id: domain.StudentId) -> None:
        at = _now()
        async with self._session_maker.begin() as session:
            relation = await self._repo.get_locked_for_disconnection(
                session, student_id
            )
            if relation is None:
                raise domain.StudentNotAssigned()

            relation.disconnect_counselor(actor_id=student_id, at=at)
            await self._repo.update(session, relation)
            await self._outbox_writer.write(
                session=session,
                events=relation.collect_events(),
                schema_version=1,
            )

    async def disconnect_by_counselor(
        self,
        counselor_id: domain.CounselorId,
        student_id: domain.StudentId,
    ) -> None:
        at = _now()
        async with self._session_maker.begin() as session:
            relation = await self._repo.get_locked_for_disconnection(
                session, student_id
            )
            if relation is None or relation.assigned_counselor_id != counselor_id:
                raise errors.StudentNotAssignedToCounselor()

            relation.disconnect_counselor(actor_id=counselor_id, at=at)
            await self._repo.update(session, relation)
            await self._outbox_writer.write(
                session=session,
                events=relation.collect_events(),
                schema_version=1,
            )


class StudentProfileProjectionService:
    def __init__(
        self,
        *,
        repo: CounselorRelationRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def project_changed_profile(
        self,
        *,
        event_id: UUID,
        student_id: domain.StudentId,
        first_name: str,
        last_name: str,
        curriculum_id: domain.CurriculumId,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            await self._repo.update_student_profile(
                session,
                student_id=student_id,
                first_name=first_name,
                last_name=last_name,
                curriculum_id=curriculum_id,
                occurred_at=occurred_at,
                event_id=event_id,
            )
