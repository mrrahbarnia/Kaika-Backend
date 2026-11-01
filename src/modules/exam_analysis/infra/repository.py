from dataclasses import dataclass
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


@dataclass(frozen=True, kw_only=True)
class ExamAnalysisSummaryRecord:
    id: domain.ExamAnalysisId
    title: str
    status: domain.ExamAnalysisStatus
    exam_date: date


@dataclass(frozen=True, kw_only=True)
class CounselorExamAnalysisSummaryRecord:
    id: domain.ExamAnalysisId
    title: str
    status: domain.ExamAnalysisStatus
    exam_date: date
    read_status: domain.CounselorExamReadStatus


@dataclass(frozen=True, kw_only=True)
class ExamComparisonRecord:
    id: domain.ExamAnalysisId
    student_id: domain.UserId
    title: str
    status: domain.ExamAnalysisStatus
    exam_date: date
    report_data: domain.ExamReportDataDict | dict[str, Any] | None


@dataclass(frozen=True, kw_only=True)
class ExamSubjectDetailRecord:
    student_id: domain.UserId
    status: domain.ExamAnalysisStatus
    subject: domain.SubjectResult | None


class ExamAnalysisRepo:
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
              OR (exam_analyses.student_id = :student_id_2 AND exam_analyses.completed_at >= :assigned_at_2)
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
            id, student_id, title, exam_date, status,
            version, completed_at, counselor_read_at,
            created_at, updated_at
        ) VALUES (
            :id, :student_id, :title, :exam_date, :status,
            :version, :completed_at, :counselor_read_at,
            :created_at, :updated_at
        );
        """
        statement = pg_insert(ExamAnalysisModel).values(
            {
                ExamAnalysisModel.id: analysis.id,
                ExamAnalysisModel.student_id: analysis.student_id,
                ExamAnalysisModel.title: analysis.title,
                ExamAnalysisModel.exam_date: analysis.exam_date,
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
        """
        SELECT
            id, student_id, title, exam_date, status,
            version, created_at, updated_at, completed_at,
            counselor_read_at
        FROM exam_analyses
        WHERE id = :analysis_id
        [FOR UPDATE];
        """
        query = sa.select(ExamAnalysisModel).where(ExamAnalysisModel.id == analysis_id)
        if lock is not None:
            query = query.with_for_update()

        model = (await session.scalars(query)).one_or_none()
        if model is None:
            return None

        return await self._hydrate_analysis(session, model)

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

        SELECT
            id, exam_analysis_id, subject_id, total_questions,
            correct, wrong, unanswered, uncertain_correct,
            created_at, updated_at
        FROM exam_subject_results
        WHERE exam_analysis_id = :analysis_id
          AND subject_id = :subject_id;

        -- If subject exists:
        SELECT
            id, exam_subject_result_id, question_number,
            topic_id, response_status, reason,
            solution_understanding, created_at, updated_at
        FROM exam_question_analyses
        WHERE exam_subject_result_id = :exam_subject_result_id
        ORDER BY question_number;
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
        subject_model = await session.scalar(
            sa.select(ExamSubjectResultModel).where(
                ExamSubjectResultModel.exam_analysis_id == analysis_id,
                ExamSubjectResultModel.subject_id == subject_id,
            )
        )
        if subject_model is None:
            return ExamSubjectDetailRecord(
                student_id=student_id,
                status=analysis_status,
                subject=None,
            )

        question_models = (
            await session.scalars(
                sa.select(ExamQuestionAnalysisModel)
                .where(
                    ExamQuestionAnalysisModel.exam_subject_result_id == subject_model.id
                )
                .order_by(ExamQuestionAnalysisModel.question_number)
            )
        ).all()
        questions: dict[int, domain.QuestionAnalysis] = {
            question_model.question_number: domain.QuestionAnalysis(
                id=question_model.id,
                exam_subject_result_id=question_model.exam_subject_result_id,
                question_number=question_model.question_number,
                topic_id=question_model.topic_id,
                response_status=question_model.response_status,
                reason=question_model.reason,
                solution_understanding=question_model.solution_understanding,
                created_at=question_model.created_at,
                updated_at=question_model.updated_at,
            )
            for question_model in question_models
        }
        subject = domain.SubjectResult(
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
        SELECT
            id, student_id, title, exam_date, status,
            version, created_at, updated_at, completed_at,
            counselor_read_at
        FROM exam_analyses
        WHERE id = :analysis_id;
        """
        model = await session.scalar(
            sa.select(ExamAnalysisModel).where(ExamAnalysisModel.id == analysis_id)
        )
        if model is None:
            return None
        return self._to_analysis(model, subjects={})

    async def get_for_completion(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
        *,
        owner_id: domain.UserId,
        expected_version: int | None,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT
            id, student_id, title, exam_date, status,
            version, created_at, updated_at, completed_at,
            counselor_read_at
        FROM exam_analyses
        WHERE id = :analysis_id;
        """
        model = await session.scalar(
            sa.select(ExamAnalysisModel).where(ExamAnalysisModel.id == analysis_id)
        )
        if model is None:
            return None
        if (
            model.student_id != owner_id
            or model.status is not domain.ExamAnalysisStatus.DRAFT
            or (expected_version is not None and model.version != expected_version)
        ):
            return self._to_analysis(model, subjects={})
        return await self._hydrate_analysis(session, model)

    async def _hydrate_analysis(
        self,
        session: AsyncSession,
        model: ExamAnalysisModel,
    ) -> domain.ExamAnalysis:
        """
        SELECT
            id, exam_analysis_id, subject_id, total_questions,
            correct, wrong, unanswered, uncertain_correct,
            created_at, updated_at
        FROM exam_subject_results
        WHERE exam_analysis_id = :analysis_id
        ORDER BY created_at;

        -- If subject_models exist:
        SELECT
            id, exam_subject_result_id, question_number,
            topic_id, response_status, reason,
            solution_understanding, created_at, updated_at
        FROM exam_question_analyses
        WHERE exam_subject_result_id IN (:subject_ids...)
        ORDER BY question_number;
        """
        analysis_id = model.id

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

        return self._to_analysis(model, subjects=domain_subjects)

    @staticmethod
    def _to_analysis(
        model: ExamAnalysisModel,
        *,
        subjects: dict[domain.SubjectId, domain.SubjectResult],
    ) -> domain.ExamAnalysis:
        return domain.ExamAnalysis(
            id=model.id,
            student_id=model.student_id,
            title=model.title,
            exam_date=model.exam_date,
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
        SELECT
            id, student_id, title, exam_date, status,
            version, created_at, updated_at, completed_at,
            counselor_read_at
        FROM exam_analyses
        WHERE id = :analysis_id;

        -- If COMPLETED: delegates to get_by_id (hydrates full aggregate).
        -- If DRAFT:
        SELECT
            id, exam_analysis_id, subject_id, total_questions,
            correct, wrong, unanswered, uncertain_correct,
            created_at, updated_at
        FROM exam_subject_results
        WHERE exam_analysis_id = :analysis_id
          AND subject_id = :subject_id;

        -- If subject exists:
        SELECT
            id, exam_subject_result_id, question_number,
            topic_id, response_status, reason,
            solution_understanding, created_at, updated_at
        FROM exam_question_analyses
        WHERE exam_subject_result_id = :exam_subject_result_id
        ORDER BY question_number;
        """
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
            counselor_read_at=header.counselor_read_at,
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
        """
        UPDATE exam_analyses
        SET title = :title,
            exam_date = :exam_date,
            status = :status,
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
        """
        INSERT INTO exam_subject_results (
            id, exam_analysis_id, subject_id, total_questions,
            correct, wrong, unanswered, uncertain_correct,
            created_at, updated_at
        ) VALUES (
            :id, :exam_analysis_id, :subject_id, :total_questions,
            :correct, :wrong, :unanswered, :uncertain_correct,
            :created_at, :updated_at
        )
        ON CONFLICT (exam_analysis_id, subject_id) DO UPDATE
        SET total_questions = EXCLUDED.total_questions,
            correct = EXCLUDED.correct,
            wrong = EXCLUDED.wrong,
            unanswered = EXCLUDED.unanswered,
            uncertain_correct = EXCLUDED.uncertain_correct,
            updated_at = EXCLUDED.updated_at;
        """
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

    async def delete_subject_result(
        self,
        session: AsyncSession,
        *,
        analysis_id: domain.ExamAnalysisId,
        subject_id: domain.SubjectId,
    ) -> bool:
        """
        DELETE FROM exam_subject_results
        WHERE exam_analysis_id = :analysis_id
          AND subject_id = :subject_id
        RETURNING id;
        """
        statement = (
            sa.delete(ExamSubjectResultModel)
            .where(
                ExamSubjectResultModel.exam_analysis_id == analysis_id,
                ExamSubjectResultModel.subject_id == subject_id,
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
            id, exam_subject_result_id, question_number,
            topic_id, response_status, reason,
            solution_understanding, created_at, updated_at
        ) VALUES (
            :id, :exam_subject_result_id, :question_number,
            :topic_id, :response_status, :reason,
            :solution_understanding, :created_at, :updated_at
        ), ...
        ON CONFLICT (exam_subject_result_id, question_number) DO UPDATE
        SET topic_id = EXCLUDED.topic_id,
            response_status = EXCLUDED.response_status,
            reason = EXCLUDED.reason,
            solution_understanding = EXCLUDED.solution_understanding,
            updated_at = EXCLUDED.updated_at;
        """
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
        report_data: domain.ExamReportDataDict,
        now: datetime,
    ) -> None:
        """
        INSERT INTO exam_analysis_reports (
            exam_analysis_id, student_id, exam_date,
            report_data, created_at, updated_at
        ) VALUES (
            :exam_analysis_id, :student_id, :exam_date,
            :report_data, :created_at, :updated_at
        )
        ON CONFLICT (exam_analysis_id) DO UPDATE
        SET exam_date = EXCLUDED.exam_date,
            report_data = EXCLUDED.report_data,
            updated_at = EXCLUDED.updated_at;
        """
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
        """
        SELECT
            exam_analysis_id, student_id, exam_date,
            report_data, created_at, updated_at
        FROM exam_analysis_reports
        WHERE exam_analysis_id = :analysis_id;
        """
        statement = sa.select(ExamAnalysisReportModel).where(
            ExamAnalysisReportModel.exam_analysis_id == analysis_id
        )
        return (await session.scalars(statement)).one_or_none()

    async def get_for_counselor_read(
        self,
        session: AsyncSession,
        analysis_id: domain.ExamAnalysisId,
    ) -> domain.ExamAnalysis | None:
        """
        SELECT
            id, student_id, title, exam_date, status,
            version, created_at, updated_at, completed_at,
            counselor_read_at
        FROM exam_analyses
        WHERE id = :analysis_id;
        """
        model = await session.scalar(
            sa.select(ExamAnalysisModel).where(ExamAnalysisModel.id == analysis_id)
        )
        if model is None:
            return None
        return domain.ExamAnalysis(
            id=model.id,
            student_id=model.student_id,
            title=model.title,
            exam_date=model.exam_date,
            status=model.status,
            version=model.version,
            completed_at=model.completed_at,
            counselor_read_at=model.counselor_read_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
            subjects={},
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
            exam_analyses.id, exam_analyses.student_id, exam_analyses.title,
            exam_analyses.exam_date, exam_analyses.status, exam_analyses.version,
            exam_analyses.created_at, exam_analyses.updated_at, exam_analyses.completed_at,
            exam_analyses.counselor_read_at,
            exam_analysis_reports.exam_analysis_id, exam_analysis_reports.student_id,
            exam_analysis_reports.exam_date, exam_analysis_reports.report_data,
            exam_analysis_reports.created_at, exam_analysis_reports.updated_at
        FROM exam_analyses
        LEFT OUTER JOIN exam_analysis_reports
          ON exam_analysis_reports.exam_analysis_id = exam_analyses.id
        WHERE exam_analyses.id IN (:analysis_ids...);
        """
        statement = (
            sa.select(ExamAnalysisModel, sa.Nullable(ExamAnalysisReportModel))
            .outerjoin(
                ExamAnalysisReportModel,
                ExamAnalysisReportModel.exam_analysis_id == ExamAnalysisModel.id,
            )
            .where(ExamAnalysisModel.id.in_(analysis_ids))
        )
        rows = (await session.execute(statement)).tuples().all()

        return [
            ExamComparisonRecord(
                id=analysis.id,
                student_id=analysis.student_id,
                title=analysis.title,
                status=analysis.status,
                exam_date=analysis.exam_date,
                report_data=(
                    projection.report_data if projection is not None else None
                ),
            )
            for analysis, projection in rows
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
        SELECT id, title, status, exam_date
        FROM exam_analyses
        WHERE student_id = :student_id
          [AND status IN (:statuses...)]
          [AND (
              (exam_date >= :start_date_1 AND exam_date <= :end_date_1)
              OR ...
          )]
          [AND (exam_date, id) < (:cursor_exam_date, :cursor_id)]
        ORDER BY exam_date DESC, id DESC
        LIMIT :limit;
        """
        statement = sa.select(
            ExamAnalysisModel.id,
            ExamAnalysisModel.title,
            ExamAnalysisModel.status,
            ExamAnalysisModel.exam_date,
        ).where(ExamAnalysisModel.student_id == student_id)
        if statuses is not None:
            statement = statement.where(ExamAnalysisModel.status.in_(statuses))
        if exam_date_ranges is not None:
            statement = statement.where(
                sa.or_(
                    *(
                        sa.and_(
                            ExamAnalysisModel.exam_date >= start_date,
                            ExamAnalysisModel.exam_date <= end_date,
                        )
                        for start_date, end_date in exam_date_ranges
                    )
                )
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(ExamAnalysisModel.exam_date, ExamAnalysisModel.id) < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        ExamAnalysisModel.exam_date.desc(),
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
                title=row[1],
                status=row[2],
                exam_date=row[3],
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
            id, title, status, exam_date,
            CASE
                WHEN counselor_read_at IS NOT NULL THEN 'READ'
                WHEN completed_at < :assigned_at THEN 'UNASSIGNED'
                ELSE 'UNREAD'
            END AS read_status
        FROM exam_analyses
        WHERE student_id = :student_id
          AND status = 'COMPLETED'
          [AND read_status filter conditions]
          [AND (
              (exam_date >= :start_date_1 AND exam_date <= :end_date_1)
              OR ...
          )]
          [AND (exam_date, id) < (:cursor_exam_date, :cursor_id)]
        ORDER BY exam_date DESC, id DESC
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
        statement = sa.select(
            ExamAnalysisModel.id,
            ExamAnalysisModel.title,
            ExamAnalysisModel.status,
            ExamAnalysisModel.exam_date,
            read_status_expr,
        ).where(
            ExamAnalysisModel.student_id == student_id,
            ExamAnalysisModel.status == domain.ExamAnalysisStatus.COMPLETED,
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
                            ExamAnalysisModel.exam_date >= start_date,
                            ExamAnalysisModel.exam_date <= end_date,
                        )
                        for start_date, end_date in exam_date_ranges
                    )
                )
            )
        if cursor is not None:
            statement = statement.where(
                sa.tuple_(ExamAnalysisModel.exam_date, ExamAnalysisModel.id) < cursor
            )
        rows = (
            (
                await session.execute(
                    statement.order_by(
                        ExamAnalysisModel.exam_date.desc(),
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
                title=row[1],
                status=row[2],
                exam_date=row[3],
                read_status=domain.CounselorExamReadStatus(row[4]),
            )
            for row in rows
        ]

    async def has_active_draft(
        self,
        session: AsyncSession,
        student_id: domain.UserId,
    ) -> bool:
        """
        SELECT EXISTS (
            SELECT 1
            FROM exam_analyses
            WHERE student_id = :student_id
              AND status = 'DRAFT'
        );
        """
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
        """
        SELECT COUNT(*)
        FROM exam_analyses
        WHERE student_id = :student_id
          AND exam_date >= :start_date
          AND exam_date <= :end_date
          [AND id != :exclude_id];
        """
        conditions = [
            ExamAnalysisModel.student_id == student_id,
            ExamAnalysisModel.exam_date >= start_date,
            ExamAnalysisModel.exam_date <= end_date,
        ]
        if exclude_id is not None:
            conditions.append(ExamAnalysisModel.id != exclude_id)

        statement = (
            sa.select(sa.func.count()).select_from(ExamAnalysisModel).where(*conditions)
        )
        return (await session.scalar(statement)) or 0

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

    async def add_period_window(
        self,
        session: AsyncSession,
        window: domain.PeriodWindow,
    ) -> None:
        """
        INSERT INTO exam_analysis_period_windows (
            id, start_date, end_date, max_exams, created_at, updated_at
        ) VALUES (
            :id, :start_date, :end_date, :max_exams, :created_at, :updated_at
        );
        """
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
        """
        SELECT id, start_date, end_date, max_exams, created_at, updated_at
        FROM exam_analysis_period_windows
        WHERE start_date <= :target_date
          AND end_date >= :target_date
        LIMIT 1;
        """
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
        """
        SELECT id, start_date, end_date, max_exams, created_at, updated_at
        FROM exam_analysis_period_windows
        [WHERE (start_date, id) < (:cursor_start_date, :cursor_id)]
        ORDER BY start_date DESC, id DESC
        [LIMIT :limit];
        """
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
        """
        DELETE FROM exam_analysis_period_windows
        WHERE id = :window_id
        RETURNING id;
        """
        statement = (
            sa.delete(ExamPeriodWindowModel)
            .where(ExamPeriodWindowModel.id == window_id)
            .returning(ExamPeriodWindowModel.id)
        )
        deleted_id = await session.scalar(statement)
        return deleted_id is not None
