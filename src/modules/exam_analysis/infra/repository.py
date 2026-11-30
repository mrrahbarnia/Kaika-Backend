from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from ..application import errors as app_errors
from ..application.interfaces import UpcomingScheduledExamSyllabus
from .db_models import (
    ExamAnalysisModel,
    ExamAnalysisReportModel,
    ExamQuestionAnalysisModel,
    ExamSeasonModel,
    ExamSubjectResultModel,
    ScheduledExamModel,
    ScheduledExamSubjectModel,
    ScheduledExamSubjectSectionModel,
)


@dataclass(frozen=True, kw_only=True)
class AvailableScheduledExamRecord:
    id: domain.ScheduledExamId
    provider: domain.ExamProvider
    exam_season_id: domain.ExamSeasonId
    season_kind: domain.ExamSeasonKind
    season_jalali_year: int
    exam_date: date


@dataclass(frozen=True, kw_only=True)
class ScheduledExamSummaryRecord:
    id: domain.ScheduledExamId
    provider: domain.ExamProvider
    curriculum_id: domain.CurriculumId
    exam_season_id: domain.ExamSeasonId
    season_kind: domain.ExamSeasonKind
    season_jalali_year: int
    exam_date: date
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class ScheduledExamWithSeasonRecord:
    scheduled_exam: domain.ScheduledExam
    season: domain.ExamSeason


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisSummaryRecord:
    id: domain.ExamAnalysisId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
    status: domain.ExamAnalysisStatus
    exam_date: date


@dataclass(frozen=True, kw_only=True)
class CounselorExamAnalysisSummaryRecord:
    id: domain.ExamAnalysisId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
    status: domain.ExamAnalysisStatus
    exam_date: date
    read_status: domain.CounselorExamReadStatus


@dataclass(frozen=True, kw_only=True)
class ExamComparisonRecord:
    id: domain.ExamAnalysisId
    student_id: domain.UserId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
    status: domain.ExamAnalysisStatus
    exam_date: date
    report_data: domain.ExamReportDataDict | None


@dataclass(frozen=True, kw_only=True)
class ExamSubjectDetailRecord:
    student_id: domain.UserId
    status: domain.ExamAnalysisStatus
    subject: domain.SubjectResult | None


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisReportRecord:
    exam_analysis_id: domain.ExamAnalysisId
    student_id: domain.UserId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
    exam_date: date
    report_data: domain.ExamReportDataDict
    created_at: datetime
    updated_at: datetime


def _to_exam_season(model: ExamSeasonModel) -> domain.ExamSeason:
    return domain.ExamSeason(
        id=model.id,
        kind=model.kind,
        jalali_year=model.jalali_year,
        is_active=model.is_active,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class ExamAnalysisRepo:
    # ============================== Exam Seasons ==============================

    async def add_exam_season(
        self,
        session: AsyncSession,
        season: domain.ExamSeason,
    ) -> None:
        """
        [UPDATE exam_seasons SET is_active = FALSE, updated_at = :at WHERE is_active IS TRUE;]
        INSERT INTO exam_seasons (id, kind, jalali_year, is_active, created_at, updated_at)
        VALUES (...);
        """
        try:
            if season.is_active:
                await session.execute(
                    sa.update(ExamSeasonModel)
                    .where(ExamSeasonModel.is_active.is_(True))
                    .values(
                        {
                            ExamSeasonModel.is_active: False,
                            ExamSeasonModel.updated_at: season.updated_at,
                        }
                    )
                )
            await session.execute(
                sa.insert(ExamSeasonModel).values(
                    {
                        ExamSeasonModel.id: season.id,
                        ExamSeasonModel.kind: season.kind,
                        ExamSeasonModel.jalali_year: season.jalali_year,
                        ExamSeasonModel.is_active: season.is_active,
                        ExamSeasonModel.created_at: season.created_at,
                        ExamSeasonModel.updated_at: season.updated_at,
                    }
                )
            )
        except IntegrityError as exc:
            err_text = str(exc)
            if "uq_exam_seasons_kind_jalali_year" in err_text:
                raise domain.ExamSeasonAlreadyExists() from exc
            if "uq_exam_seasons_single_active" in err_text:
                raise domain.ExamSeasonActivationConflict() from exc
            raise

    async def get_exam_season_by_id(
        self,
        session: AsyncSession,
        exam_season_id: domain.ExamSeasonId,
    ) -> domain.ExamSeason | None:
        """
        SELECT id, kind, jalali_year, is_active, created_at, updated_at
        FROM exam_seasons
        WHERE id = :exam_season_id;
        """
        model = await session.scalar(
            sa.select(ExamSeasonModel).where(ExamSeasonModel.id == exam_season_id)
        )
        if model is None:
            return None
        return _to_exam_season(model)

    async def list_exam_seasons(
        self,
        session: AsyncSession,
    ) -> list[domain.ExamSeason]:
        """
        SELECT id, kind, jalali_year, is_active, created_at, updated_at
        FROM exam_seasons
        ORDER BY is_active DESC, jalali_year DESC, kind ASC;
        """
        rows = (
            await session.scalars(
                sa.select(ExamSeasonModel).order_by(
                    ExamSeasonModel.is_active.desc(),
                    ExamSeasonModel.jalali_year.desc(),
                    ExamSeasonModel.kind.asc(),
                )
            )
        ).all()

        return [_to_exam_season(row) for row in rows]

    async def activate_exam_season(
        self,
        session: AsyncSession,
        exam_season_id: domain.ExamSeasonId,
        *,
        at: datetime,
    ) -> domain.ExamSeason | None:
        """
        SELECT ... FROM exam_seasons WHERE id = :id;
        UPDATE exam_seasons SET is_active = FALSE, updated_at = :at
        WHERE is_active IS TRUE AND id <> :id;
        UPDATE exam_seasons SET is_active = TRUE, updated_at = :at
        WHERE id = :id
        RETURNING ...;
        """
        existing = await session.scalar(
            sa.select(ExamSeasonModel).where(ExamSeasonModel.id == exam_season_id)
        )
        if existing is None:
            return None

        if existing.is_active:
            return _to_exam_season(existing)

        try:
            await session.execute(
                sa.update(ExamSeasonModel)
                .where(
                    ExamSeasonModel.is_active.is_(True),
                    ExamSeasonModel.id != exam_season_id,
                )
                .values(
                    {
                        ExamSeasonModel.is_active: False,
                        ExamSeasonModel.updated_at: at,
                    }
                )
            )
            updated = await session.scalar(
                sa.update(ExamSeasonModel)
                .where(ExamSeasonModel.id == exam_season_id)
                .values(
                    {
                        ExamSeasonModel.is_active: True,
                        ExamSeasonModel.updated_at: at,
                    }
                )
                .returning(ExamSeasonModel)
            )
        except IntegrityError as exc:
            if "uq_exam_seasons_single_active" in str(exc):
                raise domain.ExamSeasonActivationConflict() from exc

            raise

        if updated is None:
            return None

        return _to_exam_season(updated)

    async def delete_exam_season(
        self,
        session: AsyncSession,
        exam_season_id: domain.ExamSeasonId,
    ) -> bool:
        """
        DELETE FROM exam_seasons
        WHERE id = :exam_season_id
        RETURNING id;
        """
        statement = (
            sa.delete(ExamSeasonModel)
            .where(ExamSeasonModel.id == exam_season_id)
            .returning(ExamSeasonModel.id)
        )
        try:
            deleted_id = await session.scalar(statement)
        except IntegrityError as exc:
            err_text = str(exc)
            if "23503" in err_text or "foreign key" in err_text.lower():
                raise domain.ExamSeasonCannotBeDeleted() from exc
            raise

        return deleted_id is not None

    # ============================== Scheduled Exams ==============================

    async def add_scheduled_exam(
        self,
        session: AsyncSession,
        scheduled_exam: domain.ScheduledExam,
    ) -> None:
        """
        INSERT INTO scheduled_exams (...) VALUES (...);
        INSERT INTO scheduled_exam_subjects (...) VALUES (...), ...;
        INSERT INTO scheduled_exam_subject_sections (...) VALUES (...), ...;
        """
        exam_statement = sa.insert(ScheduledExamModel).values(
            {
                ScheduledExamModel.id: scheduled_exam.id,
                ScheduledExamModel.provider: scheduled_exam.provider,
                ScheduledExamModel.curriculum_id: scheduled_exam.curriculum_id,
                ScheduledExamModel.exam_season_id: scheduled_exam.exam_season_id,
                ScheduledExamModel.exam_date: scheduled_exam.exam_date,
                ScheduledExamModel.created_at: scheduled_exam.created_at,
                ScheduledExamModel.updated_at: scheduled_exam.updated_at,
            }
        )
        try:
            await session.execute(exam_statement)
        except IntegrityError as exc:
            if "uq_scheduled_exams_provider_curriculum_date" in str(exc):
                raise domain.ScheduledExamAlreadyExists() from exc

            raise

        await self._insert_scheduled_exam_children(session, scheduled_exam.subjects)

    async def _insert_scheduled_exam_children(
        self,
        session: AsyncSession,
        subjects: tuple[domain.ScheduledExamSubject, ...],
    ) -> None:
        if not subjects:
            return

        subject_rows: list[dict[object, Any]] = [
            {
                ScheduledExamSubjectModel.id: subject.id,
                ScheduledExamSubjectModel.scheduled_exam_id: subject.scheduled_exam_id,
                ScheduledExamSubjectModel.subject_id: subject.subject_id,
                ScheduledExamSubjectModel.total_questions: subject.total_questions,
                ScheduledExamSubjectModel.display_order: subject.display_order,
            }
            for subject in subjects
        ]
        await session.execute(sa.insert(ScheduledExamSubjectModel).values(subject_rows))

        section_rows: list[dict[object, Any]] = [
            {
                ScheduledExamSubjectSectionModel.id: section.id,
                ScheduledExamSubjectSectionModel.scheduled_exam_subject_id: (
                    section.scheduled_exam_subject_id
                ),
                ScheduledExamSubjectSectionModel.section_id: section.section_id,
            }
            for subject in subjects
            for section in subject.sections
        ]
        if section_rows:
            await session.execute(
                sa.insert(ScheduledExamSubjectSectionModel).values(section_rows)
            )

    async def _load_scheduled_exam_subjects(
        self,
        session: AsyncSession,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> tuple[domain.ScheduledExamSubject, ...]:
        subject_models = (
            await session.scalars(
                sa.select(ScheduledExamSubjectModel)
                .where(ScheduledExamSubjectModel.scheduled_exam_id == scheduled_exam_id)
                .order_by(ScheduledExamSubjectModel.display_order.asc())
            )
        ).all()

        sections_by_subject: dict[
            domain.ScheduledExamSubjectId, list[domain.ScheduledExamSubjectSection]
        ] = {}
        if subject_models:
            subject_row_ids = [s.id for s in subject_models]
            section_models = (
                await session.scalars(
                    sa.select(ScheduledExamSubjectSectionModel)
                    .where(
                        ScheduledExamSubjectSectionModel.scheduled_exam_subject_id.in_(
                            subject_row_ids
                        )
                    )
                    .order_by(ScheduledExamSubjectSectionModel.section_id.asc())
                )
            ).all()
            for sec in section_models:
                sections_by_subject.setdefault(
                    sec.scheduled_exam_subject_id, []
                ).append(
                    domain.ScheduledExamSubjectSection(
                        id=sec.id,
                        scheduled_exam_subject_id=sec.scheduled_exam_subject_id,
                        section_id=sec.section_id,
                    )
                )

        return tuple(
            domain.ScheduledExamSubject(
                id=s.id,
                scheduled_exam_id=s.scheduled_exam_id,
                subject_id=s.subject_id,
                total_questions=s.total_questions,
                display_order=s.display_order,
                sections=tuple(sections_by_subject.get(s.id, ())),
            )
            for s in subject_models
        )

    async def get_scheduled_exam_by_id(
        self,
        session: AsyncSession,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> domain.ScheduledExam | None:
        """
        SELECT id, provider, curriculum_id, exam_season_id, exam_date, created_at, updated_at
        FROM scheduled_exams
        WHERE id = :scheduled_exam_id;
        """
        exam_model = await session.scalar(
            sa.select(ScheduledExamModel).where(
                ScheduledExamModel.id == scheduled_exam_id
            )
        )
        if exam_model is None:
            return None

        subjects = await self._load_scheduled_exam_subjects(session, scheduled_exam_id)
        return domain.ScheduledExam(
            id=exam_model.id,
            provider=exam_model.provider,
            curriculum_id=exam_model.curriculum_id,
            exam_season_id=exam_model.exam_season_id,
            exam_date=exam_model.exam_date,
            subjects=subjects,
            created_at=exam_model.created_at,
            updated_at=exam_model.updated_at,
        )

    async def get_scheduled_exam_with_season(
        self,
        session: AsyncSession,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> ScheduledExamWithSeasonRecord | None:
        """
        SELECT se.*, es.*
        FROM scheduled_exams se
        JOIN exam_seasons es ON es.id = se.exam_season_id
        WHERE se.id = :scheduled_exam_id;
        """
        row = (
            (
                await session.execute(
                    sa.select(ScheduledExamModel, ExamSeasonModel)
                    .join(
                        ExamSeasonModel,
                        ExamSeasonModel.id == ScheduledExamModel.exam_season_id,
                    )
                    .where(ScheduledExamModel.id == scheduled_exam_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None

        exam_model, season_model = row
        subjects = await self._load_scheduled_exam_subjects(session, scheduled_exam_id)
        return ScheduledExamWithSeasonRecord(
            scheduled_exam=domain.ScheduledExam(
                id=exam_model.id,
                provider=exam_model.provider,
                curriculum_id=exam_model.curriculum_id,
                exam_season_id=exam_model.exam_season_id,
                exam_date=exam_model.exam_date,
                subjects=subjects,
                created_at=exam_model.created_at,
                updated_at=exam_model.updated_at,
            ),
            season=_to_exam_season(season_model),
        )

    async def get_scheduled_exam_subject(
        self,
        session: AsyncSession,
        scheduled_exam_id: domain.ScheduledExamId,
        subject_id: domain.SubjectId,
    ) -> domain.ScheduledExamSubject | None:
        """
        SELECT id, scheduled_exam_id, subject_id, total_questions, display_order
        FROM scheduled_exam_subjects
        WHERE scheduled_exam_id = :scheduled_exam_id
          AND subject_id = :subject_id;

        SELECT id, scheduled_exam_subject_id, section_id
        FROM scheduled_exam_subject_sections
        WHERE scheduled_exam_subject_id = :scheduled_exam_subject_id
        ORDER BY section_id ASC;
        """
        subject_model = await session.scalar(
            sa.select(ScheduledExamSubjectModel).where(
                ScheduledExamSubjectModel.scheduled_exam_id == scheduled_exam_id,
                ScheduledExamSubjectModel.subject_id == subject_id,
            )
        )
        if subject_model is None:
            return None

        section_models = (
            await session.scalars(
                sa.select(ScheduledExamSubjectSectionModel)
                .where(
                    ScheduledExamSubjectSectionModel.scheduled_exam_subject_id
                    == subject_model.id
                )
                .order_by(ScheduledExamSubjectSectionModel.section_id.asc())
            )
        ).all()

        return domain.ScheduledExamSubject(
            id=subject_model.id,
            scheduled_exam_id=subject_model.scheduled_exam_id,
            subject_id=subject_model.subject_id,
            total_questions=subject_model.total_questions,
            display_order=subject_model.display_order,
            sections=tuple(
                domain.ScheduledExamSubjectSection(
                    id=sec.id,
                    scheduled_exam_subject_id=sec.scheduled_exam_subject_id,
                    section_id=sec.section_id,
                )
                for sec in section_models
            ),
        )

    async def get_scheduled_exam_subject_sections_map(
        self,
        session: AsyncSession,
        scheduled_exam_subject_id: domain.ScheduledExamSubjectId,
    ) -> dict[domain.SectionId, domain.ScheduledExamSubjectSectionId]:
        """
        SELECT section_id, id
        FROM scheduled_exam_subject_sections
        WHERE scheduled_exam_subject_id = :scheduled_exam_subject_id;
        """
        rows = (
            (
                await session.execute(
                    sa.select(
                        ScheduledExamSubjectSectionModel.section_id,
                        ScheduledExamSubjectSectionModel.id,
                    ).where(
                        ScheduledExamSubjectSectionModel.scheduled_exam_subject_id
                        == scheduled_exam_subject_id
                    )
                )
            )
            .tuples()
            .all()
        )
        return {section_id: row_id for section_id, row_id in rows}

    async def has_analyses_for_scheduled_exam(
        self,
        session: AsyncSession,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> bool:
        """
        SELECT EXISTS (
            SELECT 1 FROM exam_analyses WHERE scheduled_exam_id = :scheduled_exam_id
        );
        """
        statement = sa.select(
            sa.exists().where(ExamAnalysisModel.scheduled_exam_id == scheduled_exam_id)
        )
        return bool(await session.scalar(statement))

    async def student_has_analysis_for_scheduled_exam(
        self,
        session: AsyncSession,
        student_id: domain.UserId,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> bool:
        """
        SELECT EXISTS (
            SELECT 1
            FROM exam_analyses
            WHERE student_id = :student_id
              AND scheduled_exam_id = :scheduled_exam_id
        );
        """
        statement = sa.select(
            sa.exists().where(
                ExamAnalysisModel.student_id == student_id,
                ExamAnalysisModel.scheduled_exam_id == scheduled_exam_id,
            )
        )
        return bool(await session.scalar(statement))

    async def update_scheduled_exam(
        self,
        session: AsyncSession,
        scheduled_exam: domain.ScheduledExam,
    ) -> None:
        """
        UPDATE scheduled_exams
        SET provider = :provider,
            curriculum_id = :curriculum_id,
            exam_season_id = :exam_season_id,
            exam_date = :exam_date,
            updated_at = :updated_at
        WHERE id = :id
        RETURNING id;

        DELETE FROM scheduled_exam_subjects
        WHERE scheduled_exam_id = :id;

        -- Re-insert subjects & sections
        """
        update_stmt = (
            sa.update(ScheduledExamModel)
            .where(ScheduledExamModel.id == scheduled_exam.id)
            .values(
                {
                    ScheduledExamModel.provider: scheduled_exam.provider,
                    ScheduledExamModel.curriculum_id: scheduled_exam.curriculum_id,
                    ScheduledExamModel.exam_season_id: scheduled_exam.exam_season_id,
                    ScheduledExamModel.exam_date: scheduled_exam.exam_date,
                    ScheduledExamModel.updated_at: scheduled_exam.updated_at,
                }
            )
            .returning(ScheduledExamModel.id)
        )
        try:
            updated_id = await session.scalar(update_stmt)
            if updated_id is None:
                raise app_errors.ScheduledExamNotFound(
                    f"scheduled exam {scheduled_exam.id} not found"
                )

            await session.execute(
                sa.delete(ScheduledExamSubjectModel).where(
                    ScheduledExamSubjectModel.scheduled_exam_id == scheduled_exam.id
                )
            )
            await self._insert_scheduled_exam_children(session, scheduled_exam.subjects)
        except IntegrityError as exc:
            err_text = str(exc)
            if "uq_scheduled_exams_provider_curriculum_date" in err_text:
                raise domain.ScheduledExamAlreadyExists() from exc
            if "23503" in err_text or "foreign key" in err_text.lower():
                raise domain.ScheduledExamInUse() from exc

            raise

    async def delete_scheduled_exam(
        self,
        session: AsyncSession,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> bool:
        """
        DELETE FROM scheduled_exams
        WHERE id = :scheduled_exam_id
        RETURNING id;
        """
        statement = (
            sa.delete(ScheduledExamModel)
            .where(ScheduledExamModel.id == scheduled_exam_id)
            .returning(ScheduledExamModel.id)
        )
        try:
            deleted_id = await session.scalar(statement)
        except IntegrityError as exc:
            err_text = str(exc)
            if "23503" in err_text or "foreign key" in err_text.lower():
                raise domain.ScheduledExamInUse() from exc

            raise

        return deleted_id is not None

    async def list_scheduled_exams(
        self,
        session: AsyncSession,
        *,
        provider: domain.ExamProvider | None,
        curriculum_id: domain.CurriculumId | None,
        exam_season_id: domain.ExamSeasonId | None,
        cursor: tuple[date, domain.ScheduledExamId] | None,
        limit: int,
    ) -> list[ScheduledExamSummaryRecord]:
        """
        SELECT
            se.id, se.provider, se.curriculum_id, se.exam_season_id,
            es.kind, es.jalali_year, se.exam_date, se.created_at, se.updated_at
        FROM scheduled_exams se
        JOIN exam_seasons es ON es.id = se.exam_season_id
        WHERE ...
        ORDER BY se.exam_date DESC, se.id DESC
        LIMIT :limit;
        """
        statement = sa.select(
            ScheduledExamModel,
            ExamSeasonModel.kind,
            ExamSeasonModel.jalali_year,
        ).join(
            ExamSeasonModel,
            ExamSeasonModel.id == ScheduledExamModel.exam_season_id,
        )
        if provider is not None:
            statement = statement.where(ScheduledExamModel.provider == provider)
        if curriculum_id is not None:
            statement = statement.where(
                ScheduledExamModel.curriculum_id == curriculum_id
            )
        if exam_season_id is not None:
            statement = statement.where(
                ScheduledExamModel.exam_season_id == exam_season_id
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(ScheduledExamModel.exam_date, ScheduledExamModel.id) < cursor
            )

        rows = (
            (
                await session.execute(
                    statement.order_by(
                        ScheduledExamModel.exam_date.desc(),
                        ScheduledExamModel.id.desc(),
                    ).limit(limit)
                )
            )
            .tuples()
            .all()
        )
        return [
            ScheduledExamSummaryRecord(
                id=exam_model.id,
                provider=exam_model.provider,
                curriculum_id=exam_model.curriculum_id,
                exam_season_id=exam_model.exam_season_id,
                season_kind=season_kind,
                season_jalali_year=season_jalali_year,
                exam_date=exam_model.exam_date,
                created_at=exam_model.created_at,
                updated_at=exam_model.updated_at,
            )
            for exam_model, season_kind, season_jalali_year in rows
        ]

    async def list_available_scheduled_exams(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        curriculum_id: domain.CurriculumId,
        provider: domain.ExamProvider,
        today: date,
    ) -> list[AvailableScheduledExamRecord]:
        """
        SELECT se.id, se.provider, se.exam_season_id, es.kind, es.jalali_year, se.exam_date
        FROM scheduled_exams se
        JOIN exam_seasons es ON es.id = se.exam_season_id
        WHERE es.is_active IS TRUE
          AND se.curriculum_id = :curriculum_id
          AND se.provider = :provider
          AND se.exam_date <= :today
          AND NOT EXISTS (
              SELECT 1
              FROM exam_analyses ea
              WHERE ea.student_id = :student_id
                AND ea.scheduled_exam_id = se.id
          )
        ORDER BY se.exam_date DESC, se.id DESC;
        """
        already_taken = sa.exists(
            sa.select(sa.literal(1))
            .select_from(ExamAnalysisModel)
            .where(
                ExamAnalysisModel.student_id == student_id,
                ExamAnalysisModel.scheduled_exam_id == ScheduledExamModel.id,
            )
        )
        statement = (
            sa.select(
                ScheduledExamModel.id,
                ScheduledExamModel.provider,
                ScheduledExamModel.exam_season_id,
                ExamSeasonModel.kind,
                ExamSeasonModel.jalali_year,
                ScheduledExamModel.exam_date,
            )
            .join(
                ExamSeasonModel,
                ExamSeasonModel.id == ScheduledExamModel.exam_season_id,
            )
            .where(
                ExamSeasonModel.is_active.is_(True),
                ScheduledExamModel.curriculum_id == curriculum_id,
                ScheduledExamModel.provider == provider,
                ScheduledExamModel.exam_date <= today,
                ~already_taken,
            )
        )

        rows = (
            (
                await session.execute(
                    statement.order_by(
                        ScheduledExamModel.exam_date.desc(),
                        ScheduledExamModel.id.desc(),
                    )
                )
            )
            .tuples()
            .all()
        )
        return [
            AvailableScheduledExamRecord(
                id=row[0],
                provider=row[1],
                exam_season_id=row[2],
                season_kind=row[3],
                season_jalali_year=row[4],
                exam_date=row[5],
            )
            for row in rows
        ]

    # ============================== Exam Analyses ==============================

    async def student_ids_with_unread_completed_analysis(
        self,
        session: AsyncSession,
        *,
        assignments: dict[domain.UserId, datetime],
    ) -> frozenset[domain.UserId]:
        """
        SELECT DISTINCT exam_analyses.student_id
        FROM exam_analyses
        WHERE exam_analyses.status = 'COMPLETED'
          AND exam_analyses.counselor_read_at IS NULL
          AND (
              (exam_analyses.student_id = :student_id_1 AND exam_analyses.completed_at >= :assigned_at_1)
              OR ...
          );
        """
        if not assignments:
            return frozenset()

        student_predicates = [
            sa.and_(
                ExamAnalysisModel.student_id == student_id,
                ExamAnalysisModel.completed_at >= assigned_at,
            )
            for student_id, assigned_at in assignments.items()
        ]

        statement = (
            sa.select(ExamAnalysisModel.student_id)
            .where(
                ExamAnalysisModel.status == domain.ExamAnalysisStatus.COMPLETED,
                ExamAnalysisModel.counselor_read_at.is_(None),
                sa.or_(*student_predicates),
            )
            .distinct()
        )
        return frozenset((await session.scalars(statement)).all())

    async def add(
        self,
        session: AsyncSession,
        analysis: domain.ExamAnalysis,
    ) -> None:
        """
        INSERT INTO exam_analyses (
            id, student_id, scheduled_exam_id, status,
            version, completed_at, counselor_read_at,
            created_at, updated_at
        ) VALUES (...);
        """
        statement = sa.insert(ExamAnalysisModel).values(
            {
                ExamAnalysisModel.id: analysis.id,
                ExamAnalysisModel.student_id: analysis.student_id,
                ExamAnalysisModel.scheduled_exam_id: analysis.scheduled_exam_id,
                ExamAnalysisModel.status: analysis.status,
                ExamAnalysisModel.version: analysis.version,
                ExamAnalysisModel.completed_at: analysis.completed_at,
                ExamAnalysisModel.counselor_read_at: analysis.counselor_read_at,
                ExamAnalysisModel.created_at: analysis.created_at,
                ExamAnalysisModel.updated_at: analysis.updated_at,
            }
        )
        try:
            await session.execute(statement)
        except IntegrityError as exc:
            err_text = str(exc)
            if "uq_exam_analyses_student_draft" in err_text:
                raise domain.ExamAnalysisDraftAlreadyExists() from exc
            if "uq_exam_analyses_student_scheduled_exam" in err_text:
                raise domain.ExamAnalysisAlreadyExistsForScheduledExam() from exc
            raise

    async def get_by_id(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT ea.*, se.provider, se.exam_date
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.id = :analysis_id;
        """
        query = (
            sa.select(
                ExamAnalysisModel,
                ScheduledExamModel.provider,
                ScheduledExamModel.exam_date,
            )
            .join(
                ScheduledExamModel,
                ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
            )
            .where(ExamAnalysisModel.id == analysis_id)
        )

        row = (await session.execute(query)).tuples().one_or_none()
        if row is None:
            return None

        model, provider, exam_date = row
        return await self._hydrate_analysis(
            session, model, provider=provider, exam_date=exam_date
        )

    async def exists_by_id(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> bool:
        """
        SELECT EXISTS (
            SELECT 1 FROM exam_analyses WHERE id = :analysis_id
        );
        """
        statement = sa.select(sa.exists().where(ExamAnalysisModel.id == analysis_id))
        return bool(await session.scalar(statement))

    async def get_subject_detail(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
        subject_id: domain.SubjectId,
    ) -> ExamSubjectDetailRecord | None:
        """
        SELECT student_id, status
        FROM exam_analyses
        WHERE id = :analysis_id;

        SELECT sr.*, ses.subject_id
        FROM exam_subject_results sr
        JOIN scheduled_exam_subjects ses ON ses.id = sr.scheduled_exam_subject_id
        WHERE sr.exam_analysis_id = :analysis_id
          AND ses.subject_id = :subject_id;

        -- If subject exists:
        SELECT qa.*, sess.section_id
        FROM exam_question_analyses qa
        JOIN scheduled_exam_subject_sections sess
          ON sess.id = qa.scheduled_exam_subject_section_id
        WHERE qa.exam_subject_result_id = :exam_subject_result_id
        ORDER BY qa.question_number;
        """
        header = (
            (
                await session.execute(
                    sa.select(
                        ExamAnalysisModel.student_id,
                        ExamAnalysisModel.status,
                    ).where(ExamAnalysisModel.id == analysis_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if header is None:
            return None

        student_id, analysis_status = header
        subject_row = (
            (
                await session.execute(
                    sa.select(
                        ExamSubjectResultModel,
                        ScheduledExamSubjectModel.subject_id,
                    )
                    .join(
                        ScheduledExamSubjectModel,
                        ScheduledExamSubjectModel.id
                        == ExamSubjectResultModel.scheduled_exam_subject_id,
                    )
                    .where(
                        ExamSubjectResultModel.exam_analysis_id == analysis_id,
                        ScheduledExamSubjectModel.subject_id == subject_id,
                    )
                )
            )
            .tuples()
            .one_or_none()
        )
        if subject_row is None:
            return ExamSubjectDetailRecord(
                student_id=student_id,
                status=analysis_status,
                subject=None,
            )

        subject_model, resolved_subject_id = subject_row
        question_rows = (
            (
                await session.execute(
                    sa.select(
                        ExamQuestionAnalysisModel,
                        ScheduledExamSubjectSectionModel.section_id,
                    )
                    .join(
                        ScheduledExamSubjectSectionModel,
                        ScheduledExamSubjectSectionModel.id
                        == ExamQuestionAnalysisModel.scheduled_exam_subject_section_id,
                    )
                    .where(
                        ExamQuestionAnalysisModel.exam_subject_result_id
                        == subject_model.id
                    )
                    .order_by(ExamQuestionAnalysisModel.question_number)
                )
            )
            .tuples()
            .all()
        )
        questions: dict[int, domain.QuestionAnalysis] = {
            q_model.question_number: domain.QuestionAnalysis(
                id=q_model.id,
                exam_subject_result_id=q_model.exam_subject_result_id,
                scheduled_exam_subject_section_id=(
                    q_model.scheduled_exam_subject_section_id
                ),
                section_id=section_id,
                question_number=q_model.question_number,
                response_status=q_model.response_status,
                reason=q_model.reason,
                solution_understanding=q_model.solution_understanding,
                created_at=q_model.created_at,
                updated_at=q_model.updated_at,
            )
            for q_model, section_id in question_rows
        }
        subject = domain.SubjectResult(
            id=subject_model.id,
            exam_analysis_id=subject_model.exam_analysis_id,
            scheduled_exam_subject_id=subject_model.scheduled_exam_subject_id,
            subject_id=resolved_subject_id,
            total_questions=subject_model.total_questions,
            correct=subject_model.correct,
            wrong=subject_model.wrong,
            unanswered=subject_model.unanswered,
            uncertain_correct=subject_model.uncertain_correct,
            created_at=subject_model.created_at,
            updated_at=subject_model.updated_at,
            questions=questions,
        )
        return ExamSubjectDetailRecord(
            student_id=student_id,
            status=analysis_status,
            subject=subject,
        )

    async def get_for_deletion(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT ea.*, se.provider, se.exam_date
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.id = :analysis_id;
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        ExamAnalysisModel,
                        ScheduledExamModel.provider,
                        ScheduledExamModel.exam_date,
                    )
                    .join(
                        ScheduledExamModel,
                        ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
                    )
                    .where(ExamAnalysisModel.id == analysis_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None

        model, provider, exam_date = row

        return self._to_analysis(
            model, provider=provider, exam_date=exam_date, subjects={}
        )

    async def get_for_completion(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
        *,
        owner_id: domain.UserId,
        expected_version: int | None,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT ea.*, se.provider, se.exam_date
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.id = :analysis_id;
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        ExamAnalysisModel,
                        ScheduledExamModel.provider,
                        ScheduledExamModel.exam_date,
                    )
                    .join(
                        ScheduledExamModel,
                        ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
                    )
                    .where(ExamAnalysisModel.id == analysis_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        model, provider, exam_date = row
        if (
            model.student_id != owner_id
            or model.status is not domain.ExamAnalysisStatus.DRAFT
            or (expected_version is not None and model.version != expected_version)
        ):
            return self._to_analysis(
                model, provider=provider, exam_date=exam_date, subjects={}
            )
        return await self._hydrate_analysis(
            session, model, provider=provider, exam_date=exam_date
        )

    async def _hydrate_analysis(
        self,
        session: AsyncSession,
        model: ExamAnalysisModel,
        *,
        provider: domain.ExamProvider,
        exam_date: date,
    ) -> domain.ExamAnalysis:
        """
        SELECT sr.*, ses.subject_id
        FROM exam_subject_results sr
        JOIN scheduled_exam_subjects ses ON ses.id = sr.scheduled_exam_subject_id
        WHERE sr.exam_analysis_id = :analysis_id
        ORDER BY ses.display_order ASC, sr.created_at ASC;

        -- If subject results exist:
        SELECT qa.*, sess.section_id
        FROM exam_question_analyses qa
        JOIN scheduled_exam_subject_sections sess
          ON sess.id = qa.scheduled_exam_subject_section_id
        WHERE qa.exam_subject_result_id IN (:subject_result_ids...)
        ORDER BY qa.question_number ASC;
        """
        subject_rows = (
            (
                await session.execute(
                    sa.select(
                        ExamSubjectResultModel,
                        ScheduledExamSubjectModel.subject_id,
                    )
                    .join(
                        ScheduledExamSubjectModel,
                        ScheduledExamSubjectModel.id
                        == ExamSubjectResultModel.scheduled_exam_subject_id,
                    )
                    .where(ExamSubjectResultModel.exam_analysis_id == model.id)
                    .order_by(
                        ScheduledExamSubjectModel.display_order.asc(),
                        ExamSubjectResultModel.created_at.asc(),
                    )
                )
            )
            .tuples()
            .all()
        )

        questions_by_subject: dict[
            domain.SubjectResultId, dict[int, domain.QuestionAnalysis]
        ] = {}
        if subject_rows:
            subject_result_ids = [s_m.id for s_m, _ in subject_rows]
            question_rows = (
                (
                    await session.execute(
                        sa.select(
                            ExamQuestionAnalysisModel,
                            ScheduledExamSubjectSectionModel.section_id,
                        )
                        .join(
                            ScheduledExamSubjectSectionModel,
                            ScheduledExamSubjectSectionModel.id
                            == ExamQuestionAnalysisModel.scheduled_exam_subject_section_id,
                        )
                        .where(
                            ExamQuestionAnalysisModel.exam_subject_result_id.in_(
                                subject_result_ids
                            )
                        )
                        .order_by(ExamQuestionAnalysisModel.question_number.asc())
                    )
                )
                .tuples()
                .all()
            )
            for q_m, section_id in question_rows:
                q_domain = domain.QuestionAnalysis(
                    id=q_m.id,
                    exam_subject_result_id=q_m.exam_subject_result_id,
                    scheduled_exam_subject_section_id=(
                        q_m.scheduled_exam_subject_section_id
                    ),
                    section_id=section_id,
                    question_number=q_m.question_number,
                    response_status=q_m.response_status,
                    reason=q_m.reason,
                    solution_understanding=q_m.solution_understanding,
                    created_at=q_m.created_at,
                    updated_at=q_m.updated_at,
                )
                questions_by_subject.setdefault(q_m.exam_subject_result_id, {})[
                    q_m.question_number
                ] = q_domain

        domain_subjects: dict[domain.SubjectId, domain.SubjectResult] = {}
        for s_m, subject_id in subject_rows:
            domain_subjects[subject_id] = domain.SubjectResult(
                id=s_m.id,
                exam_analysis_id=s_m.exam_analysis_id,
                scheduled_exam_subject_id=s_m.scheduled_exam_subject_id,
                subject_id=subject_id,
                total_questions=s_m.total_questions,
                correct=s_m.correct,
                wrong=s_m.wrong,
                unanswered=s_m.unanswered,
                uncertain_correct=s_m.uncertain_correct,
                created_at=s_m.created_at,
                updated_at=s_m.updated_at,
                questions=questions_by_subject.get(s_m.id, {}),
            )

        return self._to_analysis(
            model, provider=provider, exam_date=exam_date, subjects=domain_subjects
        )

    @staticmethod
    def _to_analysis(
        model: ExamAnalysisModel,
        *,
        provider: domain.ExamProvider,
        exam_date: date,
        subjects: dict[domain.SubjectId, domain.SubjectResult],
    ) -> domain.ExamAnalysis:
        return domain.ExamAnalysis(
            id=model.id,
            student_id=model.student_id,
            scheduled_exam_id=model.scheduled_exam_id,
            provider=provider,
            exam_date=exam_date,
            status=model.status,
            version=model.version,
            completed_at=model.completed_at,
            counselor_read_at=model.counselor_read_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
            subjects=subjects,
        )

    async def get_for_subject_mutation(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
        subject_id: domain.SubjectId,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT ea.*, se.provider, se.exam_date
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.id = :analysis_id;

        -- If DRAFT, loads only the targeted subject and its questions.
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        ExamAnalysisModel,
                        ScheduledExamModel.provider,
                        ScheduledExamModel.exam_date,
                    )
                    .join(
                        ScheduledExamModel,
                        ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
                    )
                    .where(ExamAnalysisModel.id == analysis_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None

        header, provider, exam_date = row
        if header.status is not domain.ExamAnalysisStatus.DRAFT:
            return self._to_analysis(
                header, provider=provider, exam_date=exam_date, subjects={}
            )

        subject_row = (
            (
                await session.execute(
                    sa.select(
                        ExamSubjectResultModel,
                        ScheduledExamSubjectModel.subject_id,
                    )
                    .join(
                        ScheduledExamSubjectModel,
                        ScheduledExamSubjectModel.id
                        == ExamSubjectResultModel.scheduled_exam_subject_id,
                    )
                    .where(
                        ExamSubjectResultModel.exam_analysis_id == analysis_id,
                        ScheduledExamSubjectModel.subject_id == subject_id,
                    )
                )
            )
            .tuples()
            .one_or_none()
        )

        domain_subjects: dict[domain.SubjectId, domain.SubjectResult] = {}
        if subject_row is not None:
            subject_model, resolved_subject_id = subject_row
            question_rows = (
                (
                    await session.execute(
                        sa.select(
                            ExamQuestionAnalysisModel,
                            ScheduledExamSubjectSectionModel.section_id,
                        )
                        .join(
                            ScheduledExamSubjectSectionModel,
                            ScheduledExamSubjectSectionModel.id
                            == ExamQuestionAnalysisModel.scheduled_exam_subject_section_id,
                        )
                        .where(
                            ExamQuestionAnalysisModel.exam_subject_result_id
                            == subject_model.id
                        )
                        .order_by(ExamQuestionAnalysisModel.question_number.asc())
                    )
                )
                .tuples()
                .all()
            )
            questions: dict[int, domain.QuestionAnalysis] = {
                q_m.question_number: domain.QuestionAnalysis(
                    id=q_m.id,
                    exam_subject_result_id=q_m.exam_subject_result_id,
                    scheduled_exam_subject_section_id=(
                        q_m.scheduled_exam_subject_section_id
                    ),
                    section_id=section_id,
                    question_number=q_m.question_number,
                    response_status=q_m.response_status,
                    reason=q_m.reason,
                    solution_understanding=q_m.solution_understanding,
                    created_at=q_m.created_at,
                    updated_at=q_m.updated_at,
                )
                for q_m, section_id in question_rows
            }
            domain_subjects[resolved_subject_id] = domain.SubjectResult(
                id=subject_model.id,
                exam_analysis_id=subject_model.exam_analysis_id,
                scheduled_exam_subject_id=subject_model.scheduled_exam_subject_id,
                subject_id=resolved_subject_id,
                total_questions=subject_model.total_questions,
                correct=subject_model.correct,
                wrong=subject_model.wrong,
                unanswered=subject_model.unanswered,
                uncertain_correct=subject_model.uncertain_correct,
                created_at=subject_model.created_at,
                updated_at=subject_model.updated_at,
                questions=questions,
            )

        return self._to_analysis(
            header, provider=provider, exam_date=exam_date, subjects=domain_subjects
        )

    async def update(
        self,
        session: AsyncSession,
        analysis: domain.ExamAnalysis,
        *,
        expected_version: int | None = None,
    ) -> None:
        """
        UPDATE exam_analyses
        SET status = :status,
            version = :version,
            completed_at = :completed_at,
            updated_at = :updated_at
        WHERE id = :analysis_id
          [AND version = :expected_version]
        RETURNING id;
        """
        where_clause = [ExamAnalysisModel.id == analysis.id]
        if expected_version is not None:
            where_clause.append(ExamAnalysisModel.version == expected_version)

        statement = (
            sa.update(ExamAnalysisModel)
            .where(*where_clause)
            .values(
                {
                    ExamAnalysisModel.status: analysis.status,
                    ExamAnalysisModel.version: analysis.version,
                    ExamAnalysisModel.completed_at: analysis.completed_at,
                    ExamAnalysisModel.updated_at: analysis.updated_at,
                }
            )
            .returning(ExamAnalysisModel.id)
        )
        updated_id = await session.scalar(statement)
        if updated_id is None:
            existing = await session.scalar(
                sa.select(ExamAnalysisModel.version).where(
                    ExamAnalysisModel.id == analysis.id
                )
            )
            if existing is None:
                raise app_errors.ExamAnalysisNotFound(
                    f"exam analysis {analysis.id} not found"
                )
            raise app_errors.ExamAnalysisVersionConflict(
                f"exam analysis version conflict: expected {expected_version}, current is {existing}"
            )

    async def save_subject_result(
        self,
        session: AsyncSession,
        subject: domain.SubjectResult,
    ) -> None:
        """
        INSERT INTO exam_subject_results (
            id, exam_analysis_id, scheduled_exam_subject_id, total_questions,
            correct, wrong, unanswered, uncertain_correct,
            created_at, updated_at
        ) VALUES (...)
        ON CONFLICT (exam_analysis_id, scheduled_exam_subject_id) DO UPDATE ...;
        """
        statement = pg_insert(ExamSubjectResultModel).values(
            {
                ExamSubjectResultModel.id: subject.id,
                ExamSubjectResultModel.exam_analysis_id: subject.exam_analysis_id,
                ExamSubjectResultModel.scheduled_exam_subject_id: (
                    subject.scheduled_exam_subject_id
                ),
                ExamSubjectResultModel.total_questions: subject.total_questions,
                ExamSubjectResultModel.correct: subject.correct,
                ExamSubjectResultModel.wrong: subject.wrong,
                ExamSubjectResultModel.unanswered: subject.unanswered,
                ExamSubjectResultModel.uncertain_correct: subject.uncertain_correct,
                ExamSubjectResultModel.created_at: subject.created_at,
                ExamSubjectResultModel.updated_at: subject.updated_at,
            }
        )
        statement = statement.on_conflict_do_update(
            index_elements=[
                ExamSubjectResultModel.exam_analysis_id,
                ExamSubjectResultModel.scheduled_exam_subject_id,
            ],
            set_={
                ExamSubjectResultModel.total_questions: (
                    statement.excluded.total_questions
                ),
                ExamSubjectResultModel.correct: statement.excluded.correct,
                ExamSubjectResultModel.wrong: statement.excluded.wrong,
                ExamSubjectResultModel.unanswered: statement.excluded.unanswered,
                ExamSubjectResultModel.uncertain_correct: (
                    statement.excluded.uncertain_correct
                ),
                ExamSubjectResultModel.updated_at: statement.excluded.updated_at,
            },
        )
        await session.execute(statement)

    async def delete_subject_result(
        self,
        session: AsyncSession,
        *,
        analysis_id: domain.ExamAnalysisId,
        scheduled_exam_subject_id: domain.ScheduledExamSubjectId,
    ) -> bool:
        """
        DELETE FROM exam_subject_results
        WHERE exam_analysis_id = :analysis_id
          AND scheduled_exam_subject_id = :scheduled_exam_subject_id
        RETURNING id;
        """
        statement = (
            sa.delete(ExamSubjectResultModel)
            .where(
                ExamSubjectResultModel.exam_analysis_id == analysis_id,
                ExamSubjectResultModel.scheduled_exam_subject_id
                == scheduled_exam_subject_id,
            )
            .returning(ExamSubjectResultModel.id)
        )
        deleted_id = await session.scalar(statement)
        return deleted_id is not None

    async def save_question_analyses(
        self,
        session: AsyncSession,
        questions: list[domain.QuestionAnalysis],
    ) -> None:
        """
        INSERT INTO exam_question_analyses (
            id, exam_subject_result_id, scheduled_exam_subject_section_id,
            question_number, response_status, reason,
            solution_understanding, created_at, updated_at
        ) VALUES (...), ...
        ON CONFLICT (exam_subject_result_id, question_number) DO UPDATE ...;
        """
        if not questions:
            return

        values_list: list[dict[object, Any]] = [
            {
                ExamQuestionAnalysisModel.id: q.id,
                ExamQuestionAnalysisModel.exam_subject_result_id: (
                    q.exam_subject_result_id
                ),
                ExamQuestionAnalysisModel.scheduled_exam_subject_section_id: (
                    q.scheduled_exam_subject_section_id
                ),
                ExamQuestionAnalysisModel.question_number: q.question_number,
                ExamQuestionAnalysisModel.response_status: q.response_status,
                ExamQuestionAnalysisModel.reason: q.reason,
                ExamQuestionAnalysisModel.solution_understanding: (
                    q.solution_understanding
                ),
                ExamQuestionAnalysisModel.created_at: q.created_at,
                ExamQuestionAnalysisModel.updated_at: q.updated_at,
            }
            for q in questions
        ]

        statement = pg_insert(ExamQuestionAnalysisModel).values(values_list)
        statement = statement.on_conflict_do_update(
            index_elements=[
                ExamQuestionAnalysisModel.exam_subject_result_id,
                ExamQuestionAnalysisModel.question_number,
            ],
            set_={
                ExamQuestionAnalysisModel.scheduled_exam_subject_section_id: (
                    statement.excluded.scheduled_exam_subject_section_id
                ),
                ExamQuestionAnalysisModel.response_status: (
                    statement.excluded.response_status
                ),
                ExamQuestionAnalysisModel.reason: statement.excluded.reason,
                ExamQuestionAnalysisModel.solution_understanding: (
                    statement.excluded.solution_understanding
                ),
                ExamQuestionAnalysisModel.updated_at: (statement.excluded.updated_at),
            },
        )
        await session.execute(statement)

    async def save_report_projection(
        self,
        session: AsyncSession,
        *,
        analysis_id: domain.ExamAnalysisId,
        report_data: domain.ExamReportDataDict,
        now: datetime,
    ) -> None:
        """
        INSERT INTO exam_analysis_reports (
            exam_analysis_id, report_data, created_at, updated_at
        ) VALUES (
            :exam_analysis_id, :report_data, :created_at, :updated_at
        )
        ON CONFLICT (exam_analysis_id) DO UPDATE
        SET report_data = EXCLUDED.report_data,
            updated_at = EXCLUDED.updated_at;
        """
        statement = pg_insert(ExamAnalysisReportModel).values(
            {
                ExamAnalysisReportModel.exam_analysis_id: analysis_id,
                ExamAnalysisReportModel.report_data: report_data,
                ExamAnalysisReportModel.created_at: now,
                ExamAnalysisReportModel.updated_at: now,
            }
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ExamAnalysisReportModel.exam_analysis_id],
            set_={
                ExamAnalysisReportModel.report_data: (statement.excluded.report_data),
                ExamAnalysisReportModel.updated_at: (statement.excluded.updated_at),
            },
        )
        await session.execute(statement)

    async def get_report_projection(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportRecord | None:
        """
        SELECT
            r.exam_analysis_id, ea.student_id, ea.scheduled_exam_id,
            se.provider, se.exam_date, r.report_data, r.created_at, r.updated_at
        FROM exam_analysis_reports r
        JOIN exam_analyses ea ON ea.id = r.exam_analysis_id
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE r.exam_analysis_id = :analysis_id;
        """
        statement = (
            sa.select(
                ExamAnalysisReportModel.exam_analysis_id,
                ExamAnalysisModel.student_id,
                ExamAnalysisModel.scheduled_exam_id,
                ScheduledExamModel.provider,
                ScheduledExamModel.exam_date,
                ExamAnalysisReportModel.report_data,
                ExamAnalysisReportModel.created_at,
                ExamAnalysisReportModel.updated_at,
            )
            .join(
                ExamAnalysisModel,
                ExamAnalysisModel.id == ExamAnalysisReportModel.exam_analysis_id,
            )
            .join(
                ScheduledExamModel,
                ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
            )
            .where(ExamAnalysisReportModel.exam_analysis_id == analysis_id)
        )
        row = (await session.execute(statement)).tuples().one_or_none()
        if row is None:
            return None

        return ExamAnalysisReportRecord(
            exam_analysis_id=row[0],
            student_id=row[1],
            scheduled_exam_id=row[2],
            provider=row[3],
            exam_date=row[4],
            report_data=row[5],
            created_at=row[6],
            updated_at=row[7],
        )

    async def get_for_counselor_read(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT ea.*, se.provider, se.exam_date
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.id = :analysis_id;
        """
        row = (
            (
                await session.execute(
                    sa.select(
                        ExamAnalysisModel,
                        ScheduledExamModel.provider,
                        ScheduledExamModel.exam_date,
                    )
                    .join(
                        ScheduledExamModel,
                        ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
                    )
                    .where(ExamAnalysisModel.id == analysis_id)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        model, provider, exam_date = row
        return self._to_analysis(
            model, provider=provider, exam_date=exam_date, subjects={}
        )

    async def mark_counselor_read(
        self,
        session: AsyncSession,
        analysis: domain.ExamAnalysis,
    ) -> bool:
        """
        UPDATE exam_analyses
        SET counselor_read_at = :counselor_read_at
        WHERE id = :analysis_id
          AND status = 'COMPLETED'
          AND counselor_read_at IS NULL
        RETURNING id;
        """
        if analysis.counselor_read_at is None:
            raise ValueError("counselor_read_at must be set before persistence")
        statement = (
            sa.update(ExamAnalysisModel)
            .where(
                ExamAnalysisModel.id == analysis.id,
                ExamAnalysisModel.status == domain.ExamAnalysisStatus.COMPLETED,
                ExamAnalysisModel.counselor_read_at.is_(None),
            )
            .values({ExamAnalysisModel.counselor_read_at: (analysis.counselor_read_at)})
            .returning(ExamAnalysisModel.id)
        )
        return (await session.scalar(statement)) is not None

    async def get_comparison_records(
        self,
        session: AsyncSession,
        analysis_ids: tuple[domain.ExamAnalysisId, ...],
    ) -> list[ExamComparisonRecord]:
        """
        SELECT
            ea.id, ea.student_id, ea.scheduled_exam_id,
            se.provider, ea.status, se.exam_date, r.report_data
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        LEFT OUTER JOIN exam_analysis_reports r
          ON r.exam_analysis_id = ea.id
        WHERE ea.id IN (:analysis_ids...);
        """
        statement = (
            sa.select(
                ExamAnalysisModel.id,
                ExamAnalysisModel.student_id,
                ExamAnalysisModel.scheduled_exam_id,
                ScheduledExamModel.provider,
                ExamAnalysisModel.status,
                ScheduledExamModel.exam_date,
                sa.Nullable(ExamAnalysisReportModel),
            )
            .join(
                ScheduledExamModel,
                ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
            )
            .outerjoin(
                ExamAnalysisReportModel,
                ExamAnalysisReportModel.exam_analysis_id == ExamAnalysisModel.id,
            )
            .where(ExamAnalysisModel.id.in_(analysis_ids))
        )
        rows = (await session.execute(statement)).tuples().all()

        return [
            ExamComparisonRecord(
                id=analysis_id,
                student_id=student_id,
                scheduled_exam_id=scheduled_exam_id,
                provider=provider,
                status=analysis_status,
                exam_date=exam_date,
                report_data=(
                    projection.report_data if projection is not None else None
                ),
            )
            for (
                analysis_id,
                student_id,
                scheduled_exam_id,
                provider,
                analysis_status,
                exam_date,
                projection,
            ) in rows
        ]

    async def list_summaries(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        statuses: tuple[domain.ExamAnalysisStatus, ...] | None,
        exam_date_ranges: tuple[tuple[date, date], ...] | None,
        cursor: tuple[date, domain.ExamAnalysisId] | None,
        limit: int,
    ) -> list[ExamAnalysisSummaryRecord]:
        """
        SELECT ea.id, ea.scheduled_exam_id, se.provider, ea.status, se.exam_date
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.student_id = :student_id
          [AND ea.status IN (:statuses...)]
          [AND (...date ranges...)]
          [AND (se.exam_date, ea.id) < (:cursor_exam_date, :cursor_id)]
        ORDER BY se.exam_date DESC, ea.id DESC
        LIMIT :limit;
        """
        statement = (
            sa.select(
                ExamAnalysisModel.id,
                ExamAnalysisModel.scheduled_exam_id,
                ScheduledExamModel.provider,
                ExamAnalysisModel.status,
                ScheduledExamModel.exam_date,
            )
            .join(
                ScheduledExamModel,
                ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
            )
            .where(ExamAnalysisModel.student_id == student_id)
        )
        if statuses is not None:
            statement = statement.where(ExamAnalysisModel.status.in_(statuses))
        if exam_date_ranges is not None:
            statement = statement.where(
                sa.or_(
                    *(
                        sa.and_(
                            ScheduledExamModel.exam_date >= start_date,
                            ScheduledExamModel.exam_date <= end_date,
                        )
                        for start_date, end_date in exam_date_ranges
                    )
                )
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(ScheduledExamModel.exam_date, ExamAnalysisModel.id) < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        ScheduledExamModel.exam_date.desc(),
                        ExamAnalysisModel.id.desc(),
                    ).limit(limit)
                )
            )
            .tuples()
            .all()
        )

        return [
            ExamAnalysisSummaryRecord(
                id=row[0],
                scheduled_exam_id=row[1],
                provider=row[2],
                status=row[3],
                exam_date=row[4],
            )
            for row in rows
        ]

    async def list_counselor_summaries(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        assigned_at: datetime,
        read_filter: domain.CounselorExamReadStatus | None = None,
        exam_date_ranges: tuple[tuple[date, date], ...] | None,
        cursor: tuple[date, domain.ExamAnalysisId] | None,
        limit: int,
    ) -> list[CounselorExamAnalysisSummaryRecord]:
        """
        SELECT
            ea.id, ea.scheduled_exam_id, se.provider, ea.status, se.exam_date,
            CASE
                WHEN ea.counselor_read_at IS NOT NULL THEN 'read'
                WHEN ea.completed_at < :assigned_at THEN 'unassigned'
                ELSE 'unread'
            END AS read_status
        FROM exam_analyses ea
        JOIN scheduled_exams se ON se.id = ea.scheduled_exam_id
        WHERE ea.student_id = :student_id
          AND ea.status = 'COMPLETED'
          ...
        ORDER BY se.exam_date DESC, ea.id DESC
        LIMIT :limit;
        """
        read_status_expr = sa.case(
            (
                ExamAnalysisModel.counselor_read_at.is_not(None),
                sa.literal(domain.CounselorExamReadStatus.READ.value),
            ),
            (
                ExamAnalysisModel.completed_at < assigned_at,
                sa.literal(domain.CounselorExamReadStatus.UNASSIGNED.value),
            ),
            else_=sa.literal(domain.CounselorExamReadStatus.UNREAD.value),
        )
        statement = (
            sa.select(
                ExamAnalysisModel.id,
                ExamAnalysisModel.scheduled_exam_id,
                ScheduledExamModel.provider,
                ExamAnalysisModel.status,
                ScheduledExamModel.exam_date,
                read_status_expr,
            )
            .join(
                ScheduledExamModel,
                ScheduledExamModel.id == ExamAnalysisModel.scheduled_exam_id,
            )
            .where(
                ExamAnalysisModel.student_id == student_id,
                ExamAnalysisModel.status == domain.ExamAnalysisStatus.COMPLETED,
            )
        )
        if read_filter is domain.CounselorExamReadStatus.READ:
            statement = statement.where(
                ExamAnalysisModel.counselor_read_at.is_not(None)
            )
        elif read_filter is domain.CounselorExamReadStatus.UNREAD:
            statement = statement.where(
                ExamAnalysisModel.counselor_read_at.is_(None),
                ExamAnalysisModel.completed_at >= assigned_at,
            )
        elif read_filter is domain.CounselorExamReadStatus.UNASSIGNED:
            statement = statement.where(
                ExamAnalysisModel.counselor_read_at.is_(None),
                ExamAnalysisModel.completed_at < assigned_at,
            )
        if exam_date_ranges is not None:
            statement = statement.where(
                sa.or_(
                    *(
                        sa.and_(
                            ScheduledExamModel.exam_date >= start_date,
                            ScheduledExamModel.exam_date <= end_date,
                        )
                        for start_date, end_date in exam_date_ranges
                    )
                )
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(ScheduledExamModel.exam_date, ExamAnalysisModel.id) < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        ScheduledExamModel.exam_date.desc(),
                        ExamAnalysisModel.id.desc(),
                    ).limit(limit)
                )
            )
            .tuples()
            .all()
        )

        return [
            CounselorExamAnalysisSummaryRecord(
                id=row[0],
                scheduled_exam_id=row[1],
                provider=row[2],
                status=row[3],
                exam_date=row[4],
                read_status=domain.CounselorExamReadStatus(row[5]),
            )
            for row in rows
        ]

    async def delete(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> bool:
        """
        DELETE FROM exam_analyses
        WHERE id = :analysis_id
        RETURNING id;
        """
        statement = (
            sa.delete(ExamAnalysisModel)
            .where(ExamAnalysisModel.id == analysis_id)
            .returning(ExamAnalysisModel.id)
        )
        deleted_id = await session.scalar(statement)
        return deleted_id is not None


class PostgresScheduledExamScheduleLookup:
    """Narrow read-only lookup exposing ScheduledExam schedule metadata to approved consumers."""

    async def get_recent_scheduled_exam_ids_per_provider(
        self,
        session: AsyncSession,
        *,
        curriculum_id: UUID,
        exam_season_id: UUID,
        up_to_date: date,
        limit_per_provider: int,
    ) -> dict[str, frozenset[UUID]]:
        if limit_per_provider <= 0:
            empty_map: dict[str, frozenset[UUID]] = {}
            return empty_map

        ranked_subquery = (
            sa.select(
                ScheduledExamModel.provider.label("provider"),
                ScheduledExamModel.id.label("scheduled_exam_id"),
                sa.func.row_number()
                .over(
                    partition_by=ScheduledExamModel.provider,
                    order_by=(
                        ScheduledExamModel.exam_date.desc(),
                        ScheduledExamModel.id.desc(),
                    ),
                )
                .label("rn"),
            )
            .where(
                ScheduledExamModel.curriculum_id == domain.CurriculumId(curriculum_id),
                ScheduledExamModel.exam_season_id
                == domain.ExamSeasonId(exam_season_id),
                ScheduledExamModel.exam_date <= up_to_date,
            )
            .subquery()
        )
        stmt = sa.select(
            ranked_subquery.c.provider,
            ranked_subquery.c.scheduled_exam_id,
        ).where(ranked_subquery.c.rn <= limit_per_provider)
        rows = (await session.execute(stmt)).tuples().all()

        ids_by_provider: dict[str, set[UUID]] = {}
        for provider, scheduled_exam_id in rows:
            provider_key = (
                provider.value
                if isinstance(provider, domain.ExamProvider)
                else str(provider)
            )
            ids_by_provider.setdefault(provider_key, set()).add(
                UUID(str(scheduled_exam_id))
            )

        result: dict[str, frozenset[UUID]] = {
            provider_key: frozenset(exam_ids)
            for provider_key, exam_ids in ids_by_provider.items()
        }
        return result

    async def get_next_scheduled_exams(
        self,
        session: AsyncSession,
        *,
        curriculum_id: UUID,
        exam_season_id: UUID,
        providers: frozenset[str],
        after_date: date,
    ) -> tuple[UpcomingScheduledExamSyllabus, ...]:
        if not providers:
            return ()

        resolved_providers: list[domain.ExamProvider] = []
        for raw_provider in sorted(providers):
            try:
                resolved_providers.append(domain.ExamProvider(raw_provider))
            except ValueError:
                continue

        if not resolved_providers:
            return ()

        exam_stmt = (
            sa.select(ScheduledExamModel)
            .distinct(ScheduledExamModel.provider)
            .where(
                ScheduledExamModel.curriculum_id == domain.CurriculumId(curriculum_id),
                ScheduledExamModel.exam_season_id
                == domain.ExamSeasonId(exam_season_id),
                ScheduledExamModel.provider.in_(resolved_providers),
                ScheduledExamModel.exam_date > after_date,
            )
            .order_by(
                ScheduledExamModel.provider.asc(),
                ScheduledExamModel.exam_date.asc(),
                ScheduledExamModel.id.asc(),
            )
        )
        upcoming_exams = list((await session.scalars(exam_stmt)).all())
        if not upcoming_exams:
            return ()

        upcoming_ids = [exam.id for exam in upcoming_exams]
        subject_section_stmt = (
            sa.select(
                ScheduledExamSubjectModel.scheduled_exam_id,
                ScheduledExamSubjectModel.subject_id,
                ScheduledExamSubjectSectionModel.section_id,
            )
            .join(
                ScheduledExamSubjectSectionModel,
                ScheduledExamSubjectSectionModel.scheduled_exam_subject_id
                == ScheduledExamSubjectModel.id,
            )
            .where(ScheduledExamSubjectModel.scheduled_exam_id.in_(upcoming_ids))
        )
        rows = (await session.execute(subject_section_stmt)).tuples().all()

        sections_by_exam: dict[domain.ScheduledExamId, dict[UUID, set[UUID]]] = {
            exam.id: {} for exam in upcoming_exams
        }
        for exam_id, subject_id, section_id in rows:
            sections_by_exam[exam_id].setdefault(UUID(str(subject_id)), set()).add(
                UUID(str(section_id))
            )

        upcoming_exams.sort(key=lambda exam: (exam.exam_date, exam.provider.value))
        results: list[UpcomingScheduledExamSyllabus] = []
        for exam in upcoming_exams:
            frozen_subject_sections: dict[UUID, frozenset[UUID]] = {
                subj_id: frozenset(sec_ids)
                for subj_id, sec_ids in sections_by_exam[exam.id].items()
            }
            results.append(
                UpcomingScheduledExamSyllabus(
                    scheduled_exam_id=UUID(str(exam.id)),
                    provider=exam.provider.value,
                    curriculum_id=UUID(str(exam.curriculum_id)),
                    exam_season_id=UUID(str(exam.exam_season_id)),
                    exam_date=exam.exam_date,
                    title=domain.format_exam_title(exam.provider, exam.exam_date),
                    subject_sections=frozen_subject_sections,
                )
            )
        return tuple(results)
