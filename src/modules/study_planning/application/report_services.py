from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.events import OutboxWriter
from src.modules.study.application import StudyBlockSessionLookup

from .. import domain
from ..infra import ReportTargetRecord, StudyPlanReportRepo
from . import errors
from .models import (
    ActorContext,
    CompletionReportCommand,
    CompletionReportView,
    LearningReportCommand,
    LearningReportView,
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
        study_lookup: StudyBlockSessionLookup,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._study_lookup = study_lookup
        self._clock = clock or utc_now

    async def report_todo(
        self,
        actor: ActorContext,
        todo_id: domain.PlanTodoId,
        command: CompletionReportCommand,
    ) -> CompletionReportView:
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_todo_target(session, todo_id)
            if target is None:
                raise errors.StudyPlanReportTargetNotFound()

            self._require_report_access(actor, target)
            domain.assert_daily_report_window(target.plan_date, at)
            report = domain.TodoReport(
                todo_id=todo_id,
                student_id=target.student_id,
                completed=command.completed,
                note=command.note,
                at=at,
            )
            await self._repo.upsert_todo(session, report)

        return CompletionReportView(
            completed=report.completed, note=report.note, updated_at=at
        )

    async def report_activity(
        self,
        actor: ActorContext,
        block_id: domain.PlanBlockId,
        command: CompletionReportCommand,
    ) -> CompletionReportView:
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_activity_target(session, block_id)
            if target is None:
                raise errors.StudyPlanReportTargetNotFound()

            self._require_report_access(actor, target)
            domain.assert_daily_report_window(target.plan_date, at)
            if target.ends_at is not None:
                domain.assert_block_ended(block_ends_at=target.ends_at, at=at)
            report = domain.ActivityBlockReport(
                block_id=block_id,
                student_id=target.student_id,
                creator_id=target.creator_id,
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
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_question_target(session, block_id)
            if target is None:
                raise errors.StudyPlanReportTargetNotFound()

            self._require_report_access(actor, target)
            domain.assert_daily_report_window(target.plan_date, at)
            if target.ends_at is not None:
                domain.assert_block_ended(block_ends_at=target.ends_at, at=at)
            result = domain.QuestionResult(
                block_id=block_id,
                student_id=target.student_id,
                creator_id=target.creator_id,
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

    async def report_learning(
        self,
        actor: ActorContext,
        block_id: domain.PlanBlockId,
        command: LearningReportCommand,
    ) -> LearningReportView:
        at = self._clock()
        async with self._session_maker.begin() as session:
            target = await self._repo.get_learning_target(session, block_id)
            if (
                (target is None)
                or (target.starts_at is None)
                or (target.ends_at is None)
            ):
                raise errors.StudyPlanReportTargetNotFound()

            self._require_report_access(actor, target)
            domain.assert_learning_report_window(target.plan_date, at)
            domain.assert_block_ended(block_ends_at=target.ends_at, at=at)

            planned_seconds = int((target.ends_at - target.starts_at).total_seconds())
            completed_seconds = await self._study_lookup.get_completed_seconds(
                session,
                user_id=target.student_id,
                plan_block_id=block_id,
            )

            if domain.learning_block_is_complete(
                completed_seconds=completed_seconds,
                planned_seconds=planned_seconds,
            ):
                raise domain.StudyPlanReportStateConflict(
                    "a completed learning block cannot have an incomplete reason"
                )

            report = domain.LearningBlockReport(
                block_id=block_id,
                student_id=target.student_id,
                creator_id=target.creator_id,
                note=command.note,
                incomplete_reason=command.incomplete_reason,
                incomplete_reason_other_note=command.incomplete_reason_other_note,
                at=at,
            )
            await self._repo.upsert_learning(session, report)
            await self._write(session, report)

        return LearningReportView(
            note=report.note,
            incomplete_reason=report.incomplete_reason,
            incomplete_reason_other_note=report.incomplete_reason_other_note,
            updated_at=at,
        )

    async def _write(
        self,
        session: AsyncSession,
        aggregate: domain.TodoReport
        | domain.ActivityBlockReport
        | domain.QuestionResult
        | domain.LearningBlockReport,
    ) -> None:
        await self._outbox_writer.write(
            session=session, events=aggregate.collect_events(), schema_version=1
        )

    @staticmethod
    def _require_report_access(actor: ActorContext, target: ReportTargetRecord) -> None:
        if actor.is_student:
            if actor.user_id != target.student_id:
                raise errors.StudyPlanningAccessDenied(
                    "only the student owning the plan may submit reports"
                )

        else:
            if (actor.user_id != target.student_id) or (
                target.source is not domain.PlanSource.SELF
            ):
                raise errors.StudyPlanningAccessDenied(
                    "counselors and administrators may only report on their own self plans"
                )
