from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from ..application import errors as app_errors
from .db_models import (
    ExamAnalysisModel,
    ExamAnalysisReportModel,
    ExamPeriodWindowModel,
    ExamQuestionAnalysisModel,
    ExamSubjectResultModel,
)


class ExamAnalysisRepo:
    async def add(
        self,
        session: AsyncSession,
        analysis: domain.ExamAnalysis,
    ) -> None:
        statement = pg_insert(ExamAnalysisModel).values(
            {
                ExamAnalysisModel.id: analysis.id,
                ExamAnalysisModel.student_id: analysis.student_id,
                ExamAnalysisModel.title: analysis.title,
                ExamAnalysisModel.exam_date: analysis.exam_date,
                ExamAnalysisModel.status: analysis.status,
                ExamAnalysisModel.version: analysis.version,
                ExamAnalysisModel.completed_at: analysis.completed_at,
                ExamAnalysisModel.created_at: analysis.created_at,
                ExamAnalysisModel.updated_at: analysis.updated_at,
            }
        )
        try:
            await session.execute(statement)
        except IntegrityError as exc:
            if "uq_exam_analyses_student_draft" in str(exc):
                raise domain.ExamAnalysisDraftAlreadyExists() from exc
            raise

    async def get_by_id(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
        *,
        lock: DBLock | None = None,
    ) -> domain.ExamAnalysis | None:
        query = sa.select(ExamAnalysisModel).where(ExamAnalysisModel.id == analysis_id)
        if lock is not None:
            query = query.with_for_update()

        model = (await session.scalars(query)).one_or_none()
        if model is None:
            return None

        # Load all subject results for this exam analysis
        subject_query = (
            sa.select(ExamSubjectResultModel)
            .where(ExamSubjectResultModel.exam_analysis_id == analysis_id)
            .order_by(ExamSubjectResultModel.created_at)
        )
        subject_models = list((await session.scalars(subject_query)).all())

        questions_by_subject: dict[
            domain.SubjectResultId, dict[int, domain.QuestionAnalysis]
        ] = {}
        if subject_models:
            subject_ids = [s.id for s in subject_models]
            question_query = (
                sa.select(ExamQuestionAnalysisModel)
                .where(
                    ExamQuestionAnalysisModel.exam_subject_result_id.in_(subject_ids)
                )
                .order_by(ExamQuestionAnalysisModel.question_number)
            )
            question_models = (await session.scalars(question_query)).all()

            for q_m in question_models:
                q_domain = domain.QuestionAnalysis(
                    id=q_m.id,
                    exam_subject_result_id=q_m.exam_subject_result_id,
                    question_number=q_m.question_number,
                    topic_id=q_m.topic_id,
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
        for s_m in subject_models:
            s_domain = domain.SubjectResult(
                id=s_m.id,
                exam_analysis_id=s_m.exam_analysis_id,
                subject_id=s_m.subject_id,
                total_questions=s_m.total_questions,
                correct=s_m.correct,
                wrong=s_m.wrong,
                unanswered=s_m.unanswered,
                uncertain_correct=s_m.uncertain_correct,
                created_at=s_m.created_at,
                updated_at=s_m.updated_at,
                questions=questions_by_subject.get(s_m.id, {}),
            )
            domain_subjects[s_m.subject_id] = s_domain

        return domain.ExamAnalysis(
            id=model.id,
            student_id=model.student_id,
            title=model.title,
            exam_date=model.exam_date,
            status=model.status,
            version=model.version,
            completed_at=model.completed_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
            subjects=domain_subjects,
        )

    async def get_for_subject_mutation(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
        subject_id: domain.SubjectId,
    ) -> domain.ExamAnalysis | None:
        # First check root status
        header = (
            await session.scalars(
                sa.select(ExamAnalysisModel).where(ExamAnalysisModel.id == analysis_id)
            )
        ).one_or_none()
        if header is None:
            return None

        # If COMPLETED, we must load full aggregate so report can be regenerated
        if header.status is domain.ExamAnalysisStatus.COMPLETED:
            return await self.get_by_id(session, analysis_id)

        # In DRAFT, load only this subject and its questions to minimize I/O
        subject_model = (
            await session.scalars(
                sa.select(ExamSubjectResultModel).where(
                    ExamSubjectResultModel.exam_analysis_id == analysis_id,
                    ExamSubjectResultModel.subject_id == subject_id,
                )
            )
        ).one_or_none()

        domain_subjects: dict[domain.SubjectId, domain.SubjectResult] = {}
        if subject_model is not None:
            question_models = (
                await session.scalars(
                    sa.select(ExamQuestionAnalysisModel)
                    .where(
                        ExamQuestionAnalysisModel.exam_subject_result_id
                        == subject_model.id
                    )
                    .order_by(ExamQuestionAnalysisModel.question_number)
                )
            ).all()

            questions: dict[int, domain.QuestionAnalysis] = {
                q_m.question_number: domain.QuestionAnalysis(
                    id=q_m.id,
                    exam_subject_result_id=q_m.exam_subject_result_id,
                    question_number=q_m.question_number,
                    topic_id=q_m.topic_id,
                    response_status=q_m.response_status,
                    reason=q_m.reason,
                    solution_understanding=q_m.solution_understanding,
                    created_at=q_m.created_at,
                    updated_at=q_m.updated_at,
                )
                for q_m in question_models
            }

            domain_subjects[subject_id] = domain.SubjectResult(
                id=subject_model.id,
                exam_analysis_id=subject_model.exam_analysis_id,
                subject_id=subject_model.subject_id,
                total_questions=subject_model.total_questions,
                correct=subject_model.correct,
                wrong=subject_model.wrong,
                unanswered=subject_model.unanswered,
                uncertain_correct=subject_model.uncertain_correct,
                created_at=subject_model.created_at,
                updated_at=subject_model.updated_at,
                questions=questions,
            )

        return domain.ExamAnalysis(
            id=header.id,
            student_id=header.student_id,
            title=header.title,
            exam_date=header.exam_date,
            status=header.status,
            version=header.version,
            completed_at=header.completed_at,
            created_at=header.created_at,
            updated_at=header.updated_at,
            subjects=domain_subjects,
        )

    async def update(
        self,
        session: AsyncSession,
        analysis: domain.ExamAnalysis,
        *,
        expected_version: int | None = None,
    ) -> None:
        where_clause = [ExamAnalysisModel.id == analysis.id]
        if expected_version is not None:
            where_clause.append(ExamAnalysisModel.version == expected_version)

        statement = (
            sa.update(ExamAnalysisModel)
            .where(*where_clause)
            .values(
                {
                    ExamAnalysisModel.title: analysis.title,
                    ExamAnalysisModel.exam_date: analysis.exam_date,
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
        statement = pg_insert(ExamSubjectResultModel).values(
            {
                ExamSubjectResultModel.id: subject.id,
                ExamSubjectResultModel.exam_analysis_id: subject.exam_analysis_id,
                ExamSubjectResultModel.subject_id: subject.subject_id,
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
                ExamSubjectResultModel.subject_id,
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

    async def save_question_analyses(
        self,
        session: AsyncSession,
        questions: list[domain.QuestionAnalysis],
    ) -> None:
        if not questions:
            return

        values_list: list[dict[object, Any]] = [
            {
                ExamQuestionAnalysisModel.id: q.id,
                ExamQuestionAnalysisModel.exam_subject_result_id: (
                    q.exam_subject_result_id
                ),
                ExamQuestionAnalysisModel.question_number: q.question_number,
                ExamQuestionAnalysisModel.topic_id: q.topic_id,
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
                ExamQuestionAnalysisModel.topic_id: (statement.excluded.topic_id),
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
        student_id: domain.UserId,
        exam_date: date,
        report_data: dict[str, Any],
        now: datetime,
    ) -> None:
        statement = pg_insert(ExamAnalysisReportModel).values(
            {
                ExamAnalysisReportModel.exam_analysis_id: analysis_id,
                ExamAnalysisReportModel.student_id: student_id,
                ExamAnalysisReportModel.exam_date: exam_date,
                ExamAnalysisReportModel.report_data: report_data,
                ExamAnalysisReportModel.created_at: now,
                ExamAnalysisReportModel.updated_at: now,
            }
        )
        statement = statement.on_conflict_do_update(
            index_elements=[ExamAnalysisReportModel.exam_analysis_id],
            set_={
                ExamAnalysisReportModel.exam_date: statement.excluded.exam_date,
                ExamAnalysisReportModel.report_data: (statement.excluded.report_data),
                ExamAnalysisReportModel.updated_at: (statement.excluded.updated_at),
            },
        )
        await session.execute(statement)

    async def get_report_projection(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportModel | None:
        statement = sa.select(ExamAnalysisReportModel).where(
            ExamAnalysisReportModel.exam_analysis_id == analysis_id
        )
        return (await session.scalars(statement)).one_or_none()

    async def has_active_draft(
        self,
        session: AsyncSession,
        student_id: domain.UserId,
    ) -> bool:
        statement = sa.select(
            sa.exists().where(
                ExamAnalysisModel.student_id == student_id,
                ExamAnalysisModel.status == domain.ExamAnalysisStatus.DRAFT,
            )
        )
        return bool(await session.scalar(statement))

    async def count_exams_for_student_in_date_range(
        self,
        session: AsyncSession,
        student_id: domain.UserId,
        *,
        start_date: date,
        end_date: date,
        exclude_id: domain.ExamAnalysisId | None = None,
    ) -> int:
        conditions = [
            ExamAnalysisModel.student_id == student_id,
            ExamAnalysisModel.exam_date >= start_date,
            ExamAnalysisModel.exam_date <= end_date,
        ]
        if exclude_id is not None:
            conditions.append(ExamAnalysisModel.id != exclude_id)
        statement = (
            sa.select(sa.func.count())
            .select_from(ExamAnalysisModel)
            .where(*conditions)
        )
        return (await session.scalar(statement)) or 0

    async def delete(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> bool:
        statement = (
            sa.delete(ExamAnalysisModel)
            .where(ExamAnalysisModel.id == analysis_id)
            .returning(ExamAnalysisModel.id)
        )
        deleted_id = await session.scalar(statement)
        return deleted_id is not None

    async def add_period_window(
        self,
        session: AsyncSession,
        window: domain.PeriodWindow,
    ) -> None:
        statement = pg_insert(ExamPeriodWindowModel).values(
            {
                ExamPeriodWindowModel.id: window.id,
                ExamPeriodWindowModel.start_date: window.start_date,
                ExamPeriodWindowModel.end_date: window.end_date,
                ExamPeriodWindowModel.max_exams: window.max_exams,
                ExamPeriodWindowModel.created_at: window.created_at,
                ExamPeriodWindowModel.updated_at: window.updated_at,
            }
        )
        try:
            await session.execute(statement)
        except IntegrityError as exc:
            if "exclude_overlapping_period_windows" in str(exc) or "23P01" in str(exc):
                raise domain.PeriodWindowOverlap() from exc
            raise

    async def find_window_for_date(
        self,
        session: AsyncSession,
        target_date: date,
    ) -> domain.PeriodWindow | None:
        statement = sa.select(ExamPeriodWindowModel).where(
            ExamPeriodWindowModel.start_date <= target_date,
            ExamPeriodWindowModel.end_date >= target_date,
        )
        model = (await session.scalars(statement)).first()
        if model is None:
            return None

        return domain.PeriodWindow(
            id=model.id,
            start_date=model.start_date,
            end_date=model.end_date,
            max_exams=model.max_exams,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    async def list_period_windows(
        self,
        session: AsyncSession,
        *,
        cursor: tuple[date, domain.PeriodWindowId] | None = None,
        limit: int | None = None,
    ) -> list[domain.PeriodWindow]:
        statement = sa.select(ExamPeriodWindowModel)
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(
                    ExamPeriodWindowModel.start_date,
                    ExamPeriodWindowModel.id,
                )
                < cursor
            )
        statement = statement.order_by(
            ExamPeriodWindowModel.start_date.desc(),
            ExamPeriodWindowModel.id.desc(),
        )
        if limit is not None:
            statement = statement.limit(limit)
        models = (await session.scalars(statement)).all()
        return [
            domain.PeriodWindow(
                id=m.id,
                start_date=m.start_date,
                end_date=m.end_date,
                max_exams=m.max_exams,
                created_at=m.created_at,
                updated_at=m.updated_at,
            )
            for m in models
        ]

    async def delete_period_window(
        self,
        session: AsyncSession,
        window_id: domain.PeriodWindowId,
    ) -> bool:
        statement = (
            sa.delete(ExamPeriodWindowModel)
            .where(ExamPeriodWindowModel.id == window_id)
            .returning(ExamPeriodWindowModel.id)
        )
        deleted_id = await session.scalar(statement)
        return deleted_id is not None

