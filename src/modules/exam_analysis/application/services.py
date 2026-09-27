from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.modules.learning_directory.application import CatalogItemLookup

from .. import domain
from ..infra import ExamAnalysisRepo
from . import errors
from .models import (
    ActorContext,
    CompleteExamAnalysisCommand,
    CreateExamAnalysisCommand,
    ExamAnalysisDetailView,
    UpsertQuestionAnalysesCommand,
    UpsertSubjectResultCommand,
    to_exam_analysis_detail_view,
)


def _now() -> datetime:
    return datetime.now(UTC)


class ExamAnalysisService:
    def __init__(
        self,
        *,
        session_maker: async_sessionmaker[AsyncSession],
        repo: ExamAnalysisRepo,
        outbox_writer: OutboxWriter,
        scoring_policy: domain.ExamScoringPolicy,
        catalog_lookup: CatalogItemLookup | None = None,
    ) -> None:
        self._session_maker = session_maker
        self._repo = repo
        self._outbox_writer = outbox_writer
        self._scoring_policy = scoring_policy
        self._catalog_lookup = catalog_lookup

    async def create_draft(
        self,
        actor: ActorContext,
        command: CreateExamAnalysisCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis_id = domain.ExamAnalysisId(uuid7())
            analysis = domain.ExamAnalysis.create_draft(
                id=analysis_id,
                student_id=actor.user_id,
                title=command.title,
                exam_date=command.exam_date,
                at=now,
            )
            await self._repo.add(session, analysis)
            return to_exam_analysis_detail_view(analysis)

    async def upsert_subject_result(
        self,
        actor: ActorContext,
        command: UpsertSubjectResultCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            if self._catalog_lookup is not None:
                is_active = await self._catalog_lookup.is_active(
                    session, command.subject_id
                )
                if not is_active:
                    raise errors.ExamAnalysisCatalogItemNotFound(
                        f"learning directory subject {command.subject_id} not found"
                    )

            expected_version = analysis.version
            subject = analysis.upsert_subject(
                subject_id=command.subject_id,
                total_questions=command.total_questions,
                correct=command.correct,
                wrong=command.wrong,
                unanswered=command.unanswered,
                uncertain_correct=command.uncertain_correct,
                at=now,
            )

            await self._repo.save_subject_result(session, subject)

            report_data: dict[str, Any] | None = None
            if analysis.status is domain.ExamAnalysisStatus.COMPLETED:
                report_data = domain.generate_exam_report_data(
                    analysis, self._scoring_policy
                )
                await self._repo.save_report_projection(
                    session,
                    analysis_id=analysis.id,
                    student_id=analysis.student_id,
                    exam_date=analysis.exam_date,
                    report_data=report_data,
                    now=now,
                )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

            events = analysis.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )

            return to_exam_analysis_detail_view(analysis, report=report_data)

    async def batch_upsert_question_analyses(
        self,
        actor: ActorContext,
        command: UpsertQuestionAnalysesCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            subject = analysis.subjects.get(command.subject_id)
            if subject is None:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            if self._catalog_lookup is not None:
                topic_ids = frozenset(q.topic_id for q in command.questions)
                if topic_ids:
                    active_topics = await self._catalog_lookup.active_ids(
                        session, topic_ids
                    )
                    if active_topics != topic_ids:
                        missing = topic_ids - active_topics
                        raise errors.ExamAnalysisCatalogItemNotFound(
                            f"learning directory topics not found: {missing}"
                        )

            incoming_questions = [
                domain.QuestionAnalysis(
                    id=domain.QuestionAnalysisId(uuid7()),
                    exam_subject_result_id=subject.id,
                    question_number=q.question_number,
                    topic_id=q.topic_id,
                    response_status=q.response_status,
                    reason=q.reason,
                    solution_understanding=q.solution_understanding,
                    created_at=now,
                    updated_at=now,
                )
                for q in command.questions
            ]

            expected_version = analysis.version
            saved_questions = analysis.upsert_questions(
                subject_id=command.subject_id,
                incoming_questions=incoming_questions,
                at=now,
            )

            await self._repo.save_question_analyses(session, saved_questions)

            report_data: dict[str, Any] | None = None
            if analysis.status is domain.ExamAnalysisStatus.COMPLETED:
                report_data = domain.generate_exam_report_data(
                    analysis, self._scoring_policy
                )
                await self._repo.save_report_projection(
                    session,
                    analysis_id=analysis.id,
                    student_id=analysis.student_id,
                    exam_date=analysis.exam_date,
                    report_data=report_data,
                    now=now,
                )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

            events = analysis.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )

            return to_exam_analysis_detail_view(analysis, report=report_data)

    async def complete(
        self,
        actor: ActorContext,
        command: CompleteExamAnalysisCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_by_id(session, command.exam_analysis_id)
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is domain.ExamAnalysisStatus.COMPLETED:
                raise domain.ExamAnalysisAlreadyCompleted(
                    "exam analysis is already completed"
                )

            if command.version is not None and analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            expected_version = analysis.version
            report_data = analysis.complete(self._scoring_policy, at=now)

            await self._repo.save_report_projection(
                session,
                analysis_id=analysis.id,
                student_id=analysis.student_id,
                exam_date=analysis.exam_date,
                report_data=report_data,
                now=now,
            )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

            events = analysis.collect_events()
            await self._outbox_writer.write(
                session=session, events=events, schema_version=1
            )

            return to_exam_analysis_detail_view(analysis, report=report_data)
