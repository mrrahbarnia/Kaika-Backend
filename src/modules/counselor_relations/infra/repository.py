import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import (
    CounselorInvitationModel,
    StudentProfileProjectionModel,
    StudentRelationModel,
)

_PERSIAN_CHARACTER_TRANSLATION = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"})


def _normalize_search_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value)
    normalized = normalized.translate(_PERSIAN_CHARACTER_TRANSLATION).casefold()
    return " ".join(normalized.split())


@dataclass(frozen=True)
class InvitationRecord:
    id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class ReceivedInvitationRecord:
    id: domain.InvitationId
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    status: domain.InvitationStatus
    full_name: str
    curriculum_id: domain.CurriculumId
    created_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class AssignmentRecord:
    counselor_id: domain.CounselorId
    student_id: domain.StudentId
    full_name: str
    curriculum_id: domain.CurriculumId
    assigned_at: datetime


@dataclass(frozen=True)
class StudentCounselorRecord:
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
        """
        SELECT counselor_relation_students.student_id
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id = :student_id
          AND counselor_relation_students.assigned_counselor_id = :counselor_id
        FOR KEY SHARE;
        """
        statement = (
            sa.select(StudentRelationModel.student_id)
            .where(
                StudentRelationModel.student_id == student_id,
                StudentRelationModel.assigned_counselor_id == counselor_id,
            )
            .with_for_update(read=True, key_share=True)
        )
        return (await session.scalar(statement)) is not None

    async def get_assigned_at(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_id: UUID,
    ) -> datetime | None:
        """
        SELECT counselor_relation_students.assigned_at
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id = :student_id
          AND counselor_relation_students.assigned_counselor_id = :counselor_id
        FOR KEY SHARE;
        """
        statement = (
            sa.select(StudentRelationModel.assigned_at)
            .where(
                StudentRelationModel.student_id == student_id,
                StudentRelationModel.assigned_counselor_id == counselor_id,
            )
            .with_for_update(read=True, key_share=True)
        )
        return await session.scalar(statement)

    async def assigned_student_ids(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_ids: tuple[UUID, ...],
    ) -> frozenset[UUID]:
        """
        SELECT counselor_relation_students.student_id
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id IN (:student_ids)
          AND counselor_relation_students.assigned_counselor_id = :counselor_id;
        """
        if not student_ids:
            return frozenset()

        statement = sa.select(StudentRelationModel.student_id).where(
            StudentRelationModel.student_id.in_(student_ids),
            StudentRelationModel.assigned_counselor_id == counselor_id,
        )
        return frozenset((await session.scalars(statement)).all())

    async def assigned_student_assignments(
        self,
        session: AsyncSession,
        *,
        counselor_id: UUID,
        student_ids: tuple[UUID, ...],
    ) -> dict[UUID, datetime]:
        """
        SELECT counselor_relation_students.student_id, counselor_relation_students.assigned_at
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id IN (:student_ids)
          AND counselor_relation_students.assigned_counselor_id = :counselor_id;
        """
        if not student_ids:
            result_empty: dict[UUID, datetime] = {}
            return result_empty

        statement = sa.select(
            StudentRelationModel.student_id, StudentRelationModel.assigned_at
        ).where(
            StudentRelationModel.student_id.in_(student_ids),
            StudentRelationModel.assigned_counselor_id == counselor_id,
        )
        rows = (await session.execute(statement)).tuples().all()
        result: dict[UUID, datetime] = {
            row[0]: row[1] for row in rows if row[1] is not None
        }
        return result

    async def find_counselor_for_student(
        self,
        session: AsyncSession,
        *,
        student_id: UUID,
    ) -> UUID | None:
        """
        SELECT counselor_relation_students.assigned_counselor_id
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id = :student_id
          AND counselor_relation_students.assigned_counselor_id IS NOT NULL;
        """
        statement = sa.select(StudentRelationModel.assigned_counselor_id).where(
            StudentRelationModel.student_id == student_id,
            StudentRelationModel.assigned_counselor_id.is_not(None),
        )
        counselor_id = await session.scalar(statement)
        if counselor_id is None:
            return None
        return UUID(str(counselor_id))


class CounselorRelationRepository:
    async def add_student_profile(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        first_name: str,
        last_name: str,
        curriculum_id: domain.CurriculumId,
        identity_updated_at: datetime,
        at: datetime,
    ) -> None:
        """
        INSERT INTO counselor_relation_student_profiles (
            student_id, full_name, normalized_full_name, curriculum_id,
            identity_updated_at, identity_event_id, created_at, updated_at
        ) VALUES (
            :student_id, :full_name, :normalized_full_name, :curriculum_id,
            :identity_updated_at, NULL, :at, :at
        )
        ON CONFLICT (student_id) DO UPDATE SET
            full_name = CASE WHEN EXCLUDED.identity_updated_at > counselor_relation_student_profiles.identity_updated_at THEN EXCLUDED.full_name ELSE counselor_relation_student_profiles.full_name END,
            normalized_full_name = CASE WHEN EXCLUDED.identity_updated_at > counselor_relation_student_profiles.identity_updated_at THEN EXCLUDED.normalized_full_name ELSE counselor_relation_student_profiles.normalized_full_name END,
            curriculum_id = CASE WHEN EXCLUDED.identity_updated_at > counselor_relation_student_profiles.identity_updated_at THEN EXCLUDED.curriculum_id ELSE counselor_relation_student_profiles.curriculum_id END,
            identity_updated_at = CASE WHEN EXCLUDED.identity_updated_at > counselor_relation_student_profiles.identity_updated_at THEN EXCLUDED.identity_updated_at ELSE counselor_relation_student_profiles.identity_updated_at END,
            identity_event_id = CASE WHEN EXCLUDED.identity_updated_at > counselor_relation_student_profiles.identity_updated_at THEN EXCLUDED.identity_event_id ELSE counselor_relation_student_profiles.identity_event_id END,
            updated_at = CASE WHEN EXCLUDED.identity_updated_at > counselor_relation_student_profiles.identity_updated_at THEN EXCLUDED.updated_at ELSE counselor_relation_student_profiles.updated_at END;
        """
        full_name = f"{first_name.strip()} {last_name.strip()}"
        statement = pg_insert(StudentProfileProjectionModel).values(
            {
                StudentProfileProjectionModel.student_id: student_id,
                StudentProfileProjectionModel.full_name: full_name,
                StudentProfileProjectionModel.normalized_full_name: (
                    _normalize_search_text(full_name)
                ),
                StudentProfileProjectionModel.curriculum_id: curriculum_id,
                StudentProfileProjectionModel.identity_updated_at: (
                    identity_updated_at
                ),
                StudentProfileProjectionModel.identity_event_id: None,
                StudentProfileProjectionModel.created_at: at,
                StudentProfileProjectionModel.updated_at: at,
            }
        )
        excluded = statement.excluded
        newer = excluded.identity_updated_at > (
            StudentProfileProjectionModel.identity_updated_at
        )
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[StudentProfileProjectionModel.student_id],
                set_={
                    StudentProfileProjectionModel.full_name: sa.case(
                        (newer, excluded.full_name),
                        else_=StudentProfileProjectionModel.full_name,
                    ),
                    StudentProfileProjectionModel.normalized_full_name: sa.case(
                        (newer, excluded.normalized_full_name),
                        else_=StudentProfileProjectionModel.normalized_full_name,
                    ),
                    StudentProfileProjectionModel.curriculum_id: sa.case(
                        (newer, excluded.curriculum_id),
                        else_=StudentProfileProjectionModel.curriculum_id,
                    ),
                    StudentProfileProjectionModel.identity_updated_at: sa.case(
                        (newer, excluded.identity_updated_at),
                        else_=StudentProfileProjectionModel.identity_updated_at,
                    ),
                    StudentProfileProjectionModel.identity_event_id: sa.case(
                        (newer, excluded.identity_event_id),
                        else_=StudentProfileProjectionModel.identity_event_id,
                    ),
                    StudentProfileProjectionModel.updated_at: sa.case(
                        (newer, excluded.updated_at),
                        else_=StudentProfileProjectionModel.updated_at,
                    ),
                },
            )
        )

    async def update_student_profile(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        first_name: str,
        last_name: str,
        curriculum_id: domain.CurriculumId,
        occurred_at: datetime,
        event_id: UUID,
    ) -> None:
        """
        UPDATE counselor_relation_student_profiles
        SET full_name = :full_name,
            normalized_full_name = :normalized_full_name,
            curriculum_id = :curriculum_id,
            identity_updated_at = :occurred_at,
            identity_event_id = :event_id,
            updated_at = :occurred_at
        WHERE counselor_relation_student_profiles.student_id = :student_id
          AND (counselor_relation_student_profiles.identity_updated_at < :occurred_at
               OR (counselor_relation_student_profiles.identity_updated_at = :occurred_at
                   AND (counselor_relation_student_profiles.identity_event_id IS NULL OR counselor_relation_student_profiles.identity_event_id < :event_id)));
        """
        full_name = f"{first_name.strip()} {last_name.strip()}"
        newer = sa.or_(
            StudentProfileProjectionModel.identity_updated_at < occurred_at,
            sa.and_(
                StudentProfileProjectionModel.identity_updated_at == occurred_at,
                sa.or_(
                    StudentProfileProjectionModel.identity_event_id.is_(None),
                    StudentProfileProjectionModel.identity_event_id < event_id,
                ),
            ),
        )
        await session.execute(
            sa.update(StudentProfileProjectionModel)
            .where(
                StudentProfileProjectionModel.student_id == student_id,
                newer,
            )
            .values(
                {
                    StudentProfileProjectionModel.full_name: full_name,
                    StudentProfileProjectionModel.normalized_full_name: (
                        _normalize_search_text(full_name)
                    ),
                    StudentProfileProjectionModel.curriculum_id: curriculum_id,
                    StudentProfileProjectionModel.identity_updated_at: occurred_at,
                    StudentProfileProjectionModel.identity_event_id: event_id,
                    StudentProfileProjectionModel.updated_at: occurred_at,
                }
            )
        )

    async def get_or_create_locked(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        created_at: datetime,
    ) -> domain.StudentCounselorRelation:
        """
        INSERT INTO counselor_relation_students (student_id, assigned_counselor_id, assigned_at, created_at, updated_at)
        VALUES (:student_id, NULL, NULL, :created_at, :created_at)
        ON CONFLICT (student_id) DO NOTHING;

        -- And calls _get_locked_by_student:
        SELECT * FROM counselor_relation_students WHERE student_id = :student_id FOR UPDATE;
        SELECT * FROM counselor_relation_invitations WHERE student_id = :student_id AND status = 'PENDING' ORDER BY id;
        """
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
        """
        SELECT counselor_relation_invitations.student_id
        FROM counselor_relation_invitations
        WHERE counselor_relation_invitations.id = :invitation_id;

        -- And calls _get_locked_by_student:
        SELECT * FROM counselor_relation_students WHERE student_id = :student_id FOR UPDATE;
        SELECT * FROM counselor_relation_invitations WHERE student_id = :student_id AND (status = 'PENDING' OR id = :invitation_id) ORDER BY id;
        """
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

    async def get_locked_for_disconnection(
        self, session: AsyncSession, student_id: domain.StudentId
    ) -> domain.StudentCounselorRelation | None:
        """
        SELECT counselor_relation_students.*
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id = :student_id
        FOR UPDATE;

        SELECT counselor_relation_invitations.*
        FROM counselor_relation_invitations
        WHERE counselor_relation_invitations.student_id = :student_id
          AND counselor_relation_invitations.counselor_id = :assigned_counselor_id
          AND counselor_relation_invitations.status = 'ACCEPTED'
        ORDER BY counselor_relation_invitations.created_at DESC;
        """
        state = await session.scalar(
            sa.select(StudentRelationModel)
            .where(StudentRelationModel.student_id == student_id)
            .with_for_update()
        )
        if (state is None) or (state.assigned_counselor_id is None):
            return None

        invitation_models = (
            await session.scalars(
                sa.select(CounselorInvitationModel)
                .where(
                    CounselorInvitationModel.student_id == student_id,
                    CounselorInvitationModel.counselor_id
                    == state.assigned_counselor_id,
                    CounselorInvitationModel.status == domain.InvitationStatus.ACCEPTED,
                )
                .order_by(CounselorInvitationModel.created_at.desc())
            )
        ).all()

        return domain.StudentCounselorRelation.rehydrate(
            student_id=domain.StudentId(state.student_id),
            assigned_counselor_id=domain.CounselorId(state.assigned_counselor_id),
            assigned_at=state.assigned_at,
            created_at=state.created_at,
            updated_at=state.updated_at,
            invitations=[self._to_domain(model) for model in invitation_models],
        )

    async def update(
        self, session: AsyncSession, relation: domain.StudentCounselorRelation
    ) -> None:
        """
        UPDATE counselor_relation_students
        SET assigned_counselor_id = :assigned_counselor_id,
            assigned_at = :assigned_at,
            updated_at = :updated_at
        WHERE counselor_relation_students.student_id = :student_id;

        INSERT INTO counselor_relation_invitations (id, counselor_id, student_id, status, created_at, decided_at)
        VALUES (:id, :counselor_id, :student_id, :status, :created_at, :decided_at)
        ON CONFLICT (id) DO UPDATE SET
            status = EXCLUDED.status,
            decided_at = EXCLUDED.decided_at;
        """
        await session.execute(
            sa.update(StudentRelationModel)
            .where(StudentRelationModel.student_id == relation.student_id)
            .values(
                {
                    StudentRelationModel.assigned_counselor_id: relation.assigned_counselor_id,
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

    async def list_by_counselor(
        self,
        session: AsyncSession,
        *,
        counselor_id: domain.CounselorId,
        status: domain.InvitationStatus | None,
        text: str | None,
        cursor: tuple[datetime, domain.InvitationId] | None,
        limit: int,
    ) -> list[ReceivedInvitationRecord]:
        """
        SELECT
            counselor_relation_invitations.id,
            counselor_relation_invitations.counselor_id,
            counselor_relation_invitations.student_id,
            counselor_relation_invitations.status,
            counselor_relation_student_profiles.full_name,
            counselor_relation_student_profiles.curriculum_id,
            counselor_relation_invitations.created_at,
            counselor_relation_invitations.decided_at
        FROM counselor_relation_invitations
        JOIN counselor_relation_student_profiles
            ON counselor_relation_student_profiles.student_id = counselor_relation_invitations.student_id
        WHERE counselor_relation_invitations.counselor_id = :counselor_id
          [AND counselor_relation_invitations.status = :status]
          [AND counselor_relation_student_profiles.normalized_full_name ILIKE :text]
          [AND (counselor_relation_invitations.created_at, counselor_relation_invitations.id) < (:cursor_created_at, :cursor_id)]
        ORDER BY counselor_relation_invitations.created_at DESC, counselor_relation_invitations.id DESC
        LIMIT :limit;
        """
        statement = (
            sa.select(
                CounselorInvitationModel.id,
                CounselorInvitationModel.counselor_id,
                CounselorInvitationModel.student_id,
                CounselorInvitationModel.status,
                StudentProfileProjectionModel.full_name,
                StudentProfileProjectionModel.curriculum_id,
                CounselorInvitationModel.created_at,
                CounselorInvitationModel.decided_at,
            )
            .join(
                StudentProfileProjectionModel,
                StudentProfileProjectionModel.student_id
                == CounselorInvitationModel.student_id,
            )
            .where(CounselorInvitationModel.counselor_id == counselor_id)
        )
        if status is not None:
            statement = statement.where(CounselorInvitationModel.status == status)
        normalized_text = _normalize_search_text(text) if text is not None else ""
        if normalized_text:
            statement = statement.where(
                StudentProfileProjectionModel.normalized_full_name.ilike(
                    f"%{normalized_text}%"
                )
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(
                    CounselorInvitationModel.created_at,
                    CounselorInvitationModel.id,
                )
                < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        CounselorInvitationModel.created_at.desc(),
                        CounselorInvitationModel.id.desc(),
                    ).limit(limit)
                )
            )
            .tuples()
            .all()
        )
        return [
            ReceivedInvitationRecord(
                id=domain.InvitationId(row[0]),
                counselor_id=domain.CounselorId(row[1]),
                student_id=domain.StudentId(row[2]),
                status=row[3],
                full_name=row[4],
                curriculum_id=domain.CurriculumId(row[5]),
                created_at=row[6],
                decided_at=row[7],
            )
            for row in rows
        ]

    async def list_by_student(
        self,
        session: AsyncSession,
        *,
        student_id: domain.StudentId,
        status: domain.InvitationStatus | None,
        cursor: tuple[datetime, domain.InvitationId] | None,
        limit: int,
    ) -> list[InvitationRecord]:
        """
        SELECT counselor_relation_invitations.*
        FROM counselor_relation_invitations
        WHERE counselor_relation_invitations.student_id = :student_id
          [AND counselor_relation_invitations.status = :status]
          [AND (counselor_relation_invitations.created_at, counselor_relation_invitations.id) < (:cursor_created_at, :cursor_id)]
        ORDER BY counselor_relation_invitations.created_at DESC, counselor_relation_invitations.id DESC
        LIMIT :limit;
        """
        statement = self._invitation_record_statement().where(
            CounselorInvitationModel.student_id == student_id
        )
        if status is not None:
            statement = statement.where(CounselorInvitationModel.status == status)
        return await self._invitation_page(session, statement, cursor, limit)

    async def list_assignments(
        self,
        session: AsyncSession,
        *,
        counselor_id: domain.CounselorId,
        text: str | None,
        curriculum_ids: frozenset[domain.CurriculumId] | None,
        cursor: tuple[datetime, domain.StudentId] | None,
        limit: int,
    ) -> list[AssignmentRecord]:
        """
        SELECT
            counselor_relation_students.assigned_counselor_id,
            counselor_relation_students.student_id,
            counselor_relation_student_profiles.full_name,
            counselor_relation_student_profiles.curriculum_id,
            counselor_relation_students.assigned_at
        FROM counselor_relation_students
        JOIN counselor_relation_student_profiles
            ON counselor_relation_student_profiles.student_id = counselor_relation_students.student_id
        WHERE counselor_relation_students.assigned_counselor_id = :counselor_id
          [AND counselor_relation_student_profiles.normalized_full_name ILIKE :text]
          [AND counselor_relation_student_profiles.curriculum_id IN (:curriculum_ids)]
          [AND (counselor_relation_students.assigned_at, counselor_relation_students.student_id) < (:cursor_assigned_at, :cursor_student_id)]
        ORDER BY counselor_relation_students.assigned_at DESC, counselor_relation_students.student_id DESC
        LIMIT :limit;
        """
        statement = (
            sa.select(
                StudentRelationModel.assigned_counselor_id,
                StudentRelationModel.student_id,
                StudentProfileProjectionModel.full_name,
                StudentProfileProjectionModel.curriculum_id,
                StudentRelationModel.assigned_at,
            )
            .join(
                StudentProfileProjectionModel,
                StudentProfileProjectionModel.student_id
                == StudentRelationModel.student_id,
            )
            .where(StudentRelationModel.assigned_counselor_id == counselor_id)
        )
        normalized_text = _normalize_search_text(text) if text is not None else ""
        if normalized_text:
            statement = statement.where(
                StudentProfileProjectionModel.normalized_full_name.ilike(
                    f"%{normalized_text}%"
                )
            )
        if curriculum_ids is not None:
            statement = statement.where(
                StudentProfileProjectionModel.curriculum_id.in_(curriculum_ids)
            )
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
                full_name=row[2],
                curriculum_id=domain.CurriculumId(row[3]),
                assigned_at=row[4],
            )
            for row in rows
            if (row[0] is not None) and (row[4] is not None)
        ]

    async def count_assignments(
        self,
        session: AsyncSession,
        *,
        counselor_id: domain.CounselorId,
        text: str | None,
        curriculum_ids: frozenset[domain.CurriculumId] | None,
    ) -> int:
        """
        SELECT COUNT(counselor_relation_students.student_id)
        FROM counselor_relation_students
        JOIN counselor_relation_student_profiles
            ON counselor_relation_student_profiles.student_id = counselor_relation_students.student_id
        WHERE counselor_relation_students.assigned_counselor_id = :counselor_id
          [AND counselor_relation_student_profiles.normalized_full_name ILIKE :text]
          [AND counselor_relation_student_profiles.curriculum_id IN (:curriculum_ids)];
        """
        statement = (
            sa.select(sa.func.count(StudentRelationModel.student_id))
            .join(
                StudentProfileProjectionModel,
                StudentProfileProjectionModel.student_id
                == StudentRelationModel.student_id,
            )
            .where(StudentRelationModel.assigned_counselor_id == counselor_id)
        )
        normalized_text = _normalize_search_text(text) if text is not None else ""
        if normalized_text:
            statement = statement.where(
                StudentProfileProjectionModel.normalized_full_name.ilike(
                    f"%{normalized_text}%"
                )
            )
        if curriculum_ids is not None:
            statement = statement.where(
                StudentProfileProjectionModel.curriculum_id.in_(curriculum_ids)
            )
        return int(await session.scalar(statement) or 0)

    async def find_assignment_by_student(
        self, session: AsyncSession, *, student_id: domain.StudentId
    ) -> StudentCounselorRecord | None:
        """
        SELECT counselor_relation_students.assigned_counselor_id, counselor_relation_students.assigned_at
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id = :student_id
          AND counselor_relation_students.assigned_counselor_id IS NOT NULL;
        """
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

        return StudentCounselorRecord(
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
        """
        SELECT counselor_relation_students.*
        FROM counselor_relation_students
        WHERE counselor_relation_students.student_id = :student_id
        FOR UPDATE;

        SELECT counselor_relation_invitations.*
        FROM counselor_relation_invitations
        WHERE counselor_relation_invitations.student_id = :student_id
          AND (counselor_relation_invitations.status = 'PENDING' [OR counselor_relation_invitations.id = :include_invitation_id])
        ORDER BY counselor_relation_invitations.id;
        """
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
    def _to_domain(model: CounselorInvitationModel) -> domain.StudentInvitation:
        return domain.StudentInvitation(
            invitation_id=domain.InvitationId(model.id),
            counselor_id=domain.CounselorId(model.counselor_id),
            student_id=domain.StudentId(model.student_id),
            status=model.status,
            created_at=model.created_at,
            decided_at=model.decided_at,
        )

    @staticmethod
    def _invitation_record_statement() -> sa.Select[tuple[CounselorInvitationModel]]:
        """
        SELECT counselor_relation_invitations.* FROM counselor_relation_invitations;
        """
        return sa.select(CounselorInvitationModel)

    async def _invitation_page(
        self,
        session: AsyncSession,
        statement: sa.Select[tuple[CounselorInvitationModel]],
        cursor: tuple[datetime, domain.InvitationId] | None,
        limit: int,
    ) -> list[InvitationRecord]:
        """
        SELECT counselor_relation_invitations.*
        FROM counselor_relation_invitations
        [WHERE (counselor_relation_invitations.created_at, counselor_relation_invitations.id) < (:cursor_created_at, :cursor_id)]
        ORDER BY counselor_relation_invitations.created_at DESC, counselor_relation_invitations.id DESC
        LIMIT :limit;
        """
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
