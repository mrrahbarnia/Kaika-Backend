from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import CounselorInvitationModel, StudentRelationModel


@dataclass(frozen=True)
class InvitationRecord:
    id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class AssignmentRecord:
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    assigned_at: datetime


class PostgresCounselorAssignmentLookup:
    async def is_assigned(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_id: UUID,
    ) -> bool:
        statement = (
            sa.select(StudentRelationModel.student_id)
            .where(
                StudentRelationModel.student_id == student_id,
                StudentRelationModel.assigned_counselor_id == counselor_id,
            )
            .with_for_update(read=True, key_share=True)
        )
        return (await session.scalar(statement)) is not None


class CounselorRelationRepository:
    async def get_or_create_locked(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        created_at: datetime,
    ) -> domain.StudentCounselorRelation:
        await session.execute(
            pg_insert(StudentRelationModel)
            .values(
                {
                    StudentRelationModel.student_id: student_id,
                    StudentRelationModel.assigned_counselor_id: None,
                    StudentRelationModel.assigned_at: None,
                    StudentRelationModel.created_at: created_at,
                    StudentRelationModel.updated_at: created_at,
                }
            )
            .on_conflict_do_nothing(index_elements=[StudentRelationModel.student_id])
        )
        return await self._get_locked_by_student(session, student_id)

    async def get_locked_by_invitation(
        self, session: AsyncSession, invitation_id: domain.InvitationId
    ) -> domain.StudentCounselorRelation | None:
        student_id = await session.scalar(
            sa.select(CounselorInvitationModel.student_id).where(
                CounselorInvitationModel.id == invitation_id
            )
        )
        if student_id is None:
            return None
        return await self._get_locked_by_student(
            session,
            domain.StudentId(student_id),
            include_invitation_id=invitation_id,
        )

    async def update(
        self, session: AsyncSession, relation: domain.StudentCounselorRelation
    ) -> None:
        await session.execute(
            sa.update(StudentRelationModel)
            .where(StudentRelationModel.student_id == relation.student_id)
            .values(
                {
                    StudentRelationModel.assigned_counselor_id: (
                        relation.assigned_counselor_id
                    ),
                    StudentRelationModel.assigned_at: relation.assigned_at,
                    StudentRelationModel.updated_at: relation.updated_at,
                }
            )
        )
        if not relation.invitations:
            return

        values: list[dict[Any, Any]] = [
            {
                CounselorInvitationModel.id: invitation.invitation_id,
                CounselorInvitationModel.counselor_id: invitation.counselor_id,
                CounselorInvitationModel.student_id: invitation.student_id,
                CounselorInvitationModel.status: invitation.status,
                CounselorInvitationModel.created_at: invitation.created_at,
                CounselorInvitationModel.decided_at: invitation.decided_at,
            }
            for invitation in relation.invitations
        ]
        excluded = pg_insert(CounselorInvitationModel).excluded
        await session.execute(
            pg_insert(CounselorInvitationModel)
            .values(values)
            .on_conflict_do_update(
                index_elements=[CounselorInvitationModel.id],
                set_={
                    CounselorInvitationModel.status: excluded.status,
                    CounselorInvitationModel.decided_at: excluded.decided_at,
                },
            )
        )

    async def list_pending_sent(
        self,
        session: AsyncSession,
        *,
        counselor_id: domain.CounselorId,
        cursor: tuple[datetime, domain.InvitationId] | None,
        limit: int,
    ) -> list[InvitationRecord]:
        statement = self._invitation_record_statement().where(
            CounselorInvitationModel.counselor_id == counselor_id,
            CounselorInvitationModel.status == domain.InvitationStatus.PENDING,
        )
        return await self._invitation_page(session, statement, cursor, limit)

    async def list_pending_received(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        cursor: tuple[datetime, domain.InvitationId] | None,
        limit: int,
    ) -> list[InvitationRecord]:
        statement = self._invitation_record_statement().where(
            CounselorInvitationModel.student_id == student_id,
            CounselorInvitationModel.status == domain.InvitationStatus.PENDING,
        )
        return await self._invitation_page(session, statement, cursor, limit)

    async def list_assignments(
        self,
        session: AsyncSession,
        *,
        counselor_id: domain.CounselorId,
        cursor: tuple[datetime, domain.StudentId] | None,
        limit: int,
    ) -> list[AssignmentRecord]:
        statement = sa.select(
            StudentRelationModel.assigned_counselor_id,
            StudentRelationModel.student_id,
            StudentRelationModel.assigned_at,
        ).where(StudentRelationModel.assigned_counselor_id == counselor_id)
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(
                    StudentRelationModel.assigned_at,
                    StudentRelationModel.student_id,
                )
                < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        StudentRelationModel.assigned_at.desc(),
                        StudentRelationModel.student_id.desc(),
                    ).limit(limit)
                )
            )
            .tuples()
            .all()
        )
        return [
            AssignmentRecord(
                counselor_id=domain.CounselorId(row[0]),
                student_id=domain.StudentId(row[1]),
                assigned_at=row[2],
            )
            for row in rows
            if (row[0] is not None) and (row[2] is not None)
        ]

    async def find_assignment_by_student(
        self, session: AsyncSession, *, student_id: domain.StudentId
    ) -> AssignmentRecord | None:
        statement = sa.select(
            StudentRelationModel.assigned_counselor_id,
            StudentRelationModel.assigned_at,
        ).where(
            StudentRelationModel.student_id == student_id,
            StudentRelationModel.assigned_counselor_id.is_not(None),
        )
        row = (await session.execute(statement)).tuples().one_or_none()
        if (row is None) or (row[0] is None) or (row[1] is None):
            return None

        return AssignmentRecord(
            counselor_id=domain.CounselorId(row[0]),
            student_id=student_id,
            assigned_at=row[1],
        )

    async def _get_locked_by_student(
        self,
        session: AsyncSession,
        student_id: domain.StudentId,
        *,
        include_invitation_id: domain.InvitationId | None = None,
    ) -> domain.StudentCounselorRelation:
        state = (
            await session.execute(
                sa.select(StudentRelationModel)
                .where(StudentRelationModel.student_id == student_id)
                .with_for_update()
            )
        ).scalar_one()
        invitation_filter = (
            CounselorInvitationModel.status == domain.InvitationStatus.PENDING
        )
        if include_invitation_id is not None:
            invitation_filter = sa.or_(
                invitation_filter,
                CounselorInvitationModel.id == include_invitation_id,
            )
        invitation_models = (
            await session.scalars(
                sa.select(CounselorInvitationModel)
                .where(
                    CounselorInvitationModel.student_id == student_id,
                    invitation_filter,
                )
                .order_by(CounselorInvitationModel.id)
            )
        ).all()
        return domain.StudentCounselorRelation.rehydrate(
            student_id=domain.StudentId(state.student_id),
            assigned_counselor_id=(
                domain.CounselorId(state.assigned_counselor_id)
                if state.assigned_counselor_id is not None
                else None
            ),
            assigned_at=state.assigned_at,
            created_at=state.created_at,
            updated_at=state.updated_at,
            invitations=[self._to_domain(model) for model in invitation_models],
        )

    @staticmethod
    def _to_domain(model: CounselorInvitationModel) -> domain.CounselorInvitation:
        return domain.CounselorInvitation(
            invitation_id=domain.InvitationId(model.id),
            counselor_id=domain.CounselorId(model.counselor_id),
            student_id=domain.StudentId(model.student_id),
            status=model.status,
            created_at=model.created_at,
            decided_at=model.decided_at,
        )

    @staticmethod
    def _invitation_record_statement() -> sa.Select[tuple[CounselorInvitationModel]]:
        return sa.select(CounselorInvitationModel)

    async def _invitation_page(
        self,
        session: AsyncSession,
        statement: sa.Select[tuple[CounselorInvitationModel]],
        cursor: tuple[datetime, domain.InvitationId] | None,
        limit: int,
    ) -> list[InvitationRecord]:
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(
                    CounselorInvitationModel.created_at,
                    CounselorInvitationModel.id,
                )
                < cursor
            )
        models = (
            await session.scalars(
                statement.order_by(
                    CounselorInvitationModel.created_at.desc(),
                    CounselorInvitationModel.id.desc(),
                ).limit(limit)
            )
        ).all()
        return [
            InvitationRecord(
                id=domain.InvitationId(model.id),
                counselor_id=domain.CounselorId(model.counselor_id),
                student_id=domain.StudentId(model.student_id),
                status=model.status,
                created_at=model.created_at,
                decided_at=model.decided_at,
            )
            for model in models
        ]
