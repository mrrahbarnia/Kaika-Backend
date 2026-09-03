from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.events import OutboxWriter

from .. import domain
from ..infra import StudyPlanReportRepo
from . import errors
from .interfaces import LearningBlockReportResult, LearningIncompleteReason
from .models import (
    ActorContext,
    CompletionReportCommand,
    CompletionReportView,
    QuestionResultCommand,
    QuestionResultView,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


class StudyPlanReportService:
    def __init__(
        self,
        *,
        repo: StudyPlanReportRepo,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._clock = clock or utc_now

    async def report_todo(
        self,
        actor: ActorContext,
        todo_id: domain.PlanTodoId,
        command: CompletionReportCommand,
    ) -> CompletionReportView:
        self._require_student(actor)
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_todo_target(session, todo_id)
            if target is None:
                raise errors.StudyPlanReportTargetNotFound()
            self._require_owner(actor, target.student_id)
            domain.assert_daily_report_window(target.plan_date, at)
            report = domain.TodoReport(
                todo_id=todo_id,
                student_id=target.student_id,
                completed=command.completed,
                note=command.note,
                at=at,
            )
            await self._repo.upsert_todo(session, report)
            await self._write(session, report)
        return CompletionReportView(
            completed=report.completed, note=report.note, updated_at=at
        )

    async def report_activity(
        self,
        actor: ActorContext,
        block_id: domain.PlanBlockId,
        command: CompletionReportCommand,
    ) -> CompletionReportView:
        self._require_student(actor)
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_activity_target(session, block_id)
            if target is None:
                raise errors.StudyPlanReportTargetNotFound()
            self._require_owner(actor, target.student_id)
            domain.assert_daily_report_window(target.plan_date, at)
            report = domain.ActivityBlockReport(
                block_id=block_id,
                student_id=target.student_id,
                completed=command.completed,
                note=command.note,
                at=at,
            )
            await self._repo.upsert_activity(session, report)
            await self._write(session, report)
        return CompletionReportView(
            completed=report.completed, note=report.note, updated_at=at
        )

    async def report_question_result(
        self,
        actor: ActorContext,
        block_id: domain.PlanBlockId,
        command: QuestionResultCommand,
    ) -> QuestionResultView:
        self._require_student(actor)
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_question_report_target(session, block_id)
            if target is None or target.questions_block_id is None:
                raise errors.StudyPlanReportTargetNotFound()
            self._require_owner(actor, target.student_id)
            domain.assert_daily_report_window(target.plan_date, at)
            result = domain.QuestionResult(
                report_block_id=block_id,
                questions_block_id=target.questions_block_id,
                student_id=target.student_id,
                actual_question_count=command.actual_question_count,
                wrong_question_count=command.wrong_question_count,
                unanswered_question_count=command.unanswered_question_count,
                wrong_reason=command.wrong_reason,
                unanswered_reason=command.unanswered_reason,
                wrong_reason_other_note=command.wrong_reason_other_note,
                unanswered_reason_other_note=command.unanswered_reason_other_note,
                note=command.note,
                at=at,
            )
            await self._repo.upsert_question_result(session, result)
            await self._write(session, result)
        return QuestionResultView(
            actual_question_count=result.actual_question_count,
            wrong_question_count=result.wrong_question_count,
            unanswered_question_count=result.unanswered_question_count,
            correct_question_count=result.correct_question_count,
            wrong_reason=result.wrong_reason,
            unanswered_reason=result.unanswered_reason,
            wrong_reason_other_note=result.wrong_reason_other_note,
            unanswered_reason_other_note=result.unanswered_reason_other_note,
            note=result.note,
            completed=True,
            updated_at=at,
        )

    async def _write(
        self,
        session: AsyncSession,
        aggregate: domain.TodoReport
        | domain.ActivityBlockReport
        | domain.QuestionResult,
    ) -> None:
        await self._outbox_writer.write(
            session=session, events=aggregate.collect_events(), schema_version=1
        )

    @staticmethod
    def _require_student(actor: ActorContext) -> None:
        if not actor.is_student:
            raise errors.StudyPlanningAccessDenied("a student account is required")

    @staticmethod
    def _require_owner(actor: ActorContext, student_id: domain.StudentId) -> None:
        if actor.user_id != student_id:
            raise errors.StudyPlanningAccessDenied(
                "only the student owning the plan may submit reports"
            )


class StudyPlanningLearningReportWriter:
    def __init__(self, repo: StudyPlanReportRepo, outbox_writer: OutboxWriter) -> None:
        self._repo = repo
        self._outbox_writer = outbox_writer

    async def write(
        self,
        session: AsyncSession,
        *,
        student_id: UUID,
        block_id: UUID,
        completed_seconds: int,
        at: datetime,
        note: str | None,
        incomplete_reason: LearningIncompleteReason | None,
        incomplete_reason_other_note: str | None,
    ) -> LearningBlockReportResult:
        try:
            return await self._write_validated(
                session,
                student_id=student_id,
                block_id=block_id,
                completed_seconds=completed_seconds,
                at=at,
                note=note,
                incomplete_reason=incomplete_reason,
                incomplete_reason_other_note=incomplete_reason_other_note,
            )
        except domain.InvalidStudyPlanReport as error:
            raise errors.StudyPlanReportContentInvalid(str(error)) from error
        except (
            domain.StudyPlanReportStateConflict,
            domain.StudyPlanReportWindowClosed,
        ) as error:
            raise errors.StudyPlanReportConflict(str(error)) from error

    async def _write_validated(
        self,
        session: AsyncSession,
        *,
        student_id: UUID,
        block_id: UUID,
        completed_seconds: int,
        at: datetime,
        note: str | None,
        incomplete_reason: LearningIncompleteReason | None,
        incomplete_reason_other_note: str | None,
    ) -> LearningBlockReportResult:
        domain_block_id = domain.PlanBlockId(block_id)
        domain_student_id = domain.StudentId(student_id)
        target = await self._repo.get_learning_target(session, domain_block_id)
        if target is None or target.starts_at is None or target.ends_at is None:
            raise errors.StudyPlanReportTargetNotFound()
        if target.student_id != domain_student_id:
            raise errors.StudyPlanningAccessDenied()
        domain.assert_learning_report_window(target.plan_date, at)
        planned_seconds = int((target.ends_at - target.starts_at).total_seconds())
        if incomplete_reason is not None:
            domain.assert_incomplete_reason_allowed(
                block_ends_at=target.ends_at,
                completed_seconds=completed_seconds,
                planned_seconds=planned_seconds,
                at=at,
            )
        report = domain.LearningBlockReport(
            block_id=domain_block_id,
            student_id=domain_student_id,
            note=note,
            incomplete_reason=(
                domain.LearningIncompleteReason(incomplete_reason)
                if incomplete_reason is not None
                else None
            ),
            incomplete_reason_other_note=incomplete_reason_other_note,
            at=at,
        )
        await self._repo.upsert_learning(session, report)
        await self._outbox_writer.write(
            session=session, events=report.collect_events(), schema_version=1
        )
        return LearningBlockReportResult(
            note=report.note,
            incomplete_reason=(
                LearningIncompleteReason(report.incomplete_reason)
                if report.incomplete_reason is not None
                else None
            ),
            incomplete_reason_other_note=report.incomplete_reason_other_note,
            updated_at=at,
        )
