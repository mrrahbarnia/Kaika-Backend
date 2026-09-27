from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from ..application import errors as app_errors
from .db_models import (
    ExamAnalysisModel,
    ExamAnalysisReportModel,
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
        await session.execute(statement)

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
