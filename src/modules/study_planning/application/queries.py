from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup

from .. import domain
from ..infra import (
    PlanDetailBlockRecord,
    PlanDetailRecord,
    PlanSummaryBlockRecord,
    PlanSummaryRecord,
    StudyPlanRepo,
)
from . import errors
from .models import (
    ActivityBlockSummaryView,
    ActivityBlockView,
    ActorContext,
    CompletionReportView,
    LearningBlockSummaryView,
    LearningReportView,
    OtherTodoView,
    PlanBlockSummaryView,
    PlanBlockView,
    PlanDetailView,
    PlanReportsView,
    PlanSummaryView,
    PlanTodoView,
    PlanView,
    QuestionResultView,
    QuestionsBlockView,
    ReviewBlockView,
    SleepTodoView,
    StudentFuturePlanStatusQueryResult,
    StudentFuturePlanStatusView,
    StudyBlockView,
    VideoBlockView,
    WakeUpTodoView,
)

_TEHRAN = ZoneInfo("Asia/Tehran")


def utc_now() -> datetime:
    return datetime.now(UTC)


def _future_tehran_plan_range(at: datetime, *, future_days: int) -> tuple[date, date]:
    local_date = at.astimezone(_TEHRAN).date()
    return local_date + timedelta(days=1), local_date + timedelta(days=future_days)


class StudyPlanQueryService:
    def __init__(
        self,
        *,
        repo: StudyPlanRepo,
        counselor_lookup: CounselorAssignmentLookup,
        session_maker: async_sessionmaker[AsyncSession],
        future_plan_days: int,
    ) -> None:
        self._repo = repo
        self._counselor_lookup = counselor_lookup
        self._session_maker = session_maker
        self._future_plan_days = future_plan_days

    async def query_future_plan_statuses(
        self,
        actor: ActorContext,
        student_ids: tuple[domain.StudentId, ...],
    ) -> StudentFuturePlanStatusQueryResult:
        if not actor.is_counselor:
            raise errors.StudyPlanningAccessDenied(
                "a counselor or administrator account is required"
            )

        range_start, range_end = _future_tehran_plan_range(
            utc_now(), future_days=self._future_plan_days
        )
        raw_student_ids = tuple(UUID(str(student_id)) for student_id in student_ids)
        async with self._session_maker() as session:
            assigned_ids = await self._counselor_lookup.assigned_student_ids(
                session,
                counselor_id=actor.user_id,
                student_ids=raw_student_ids,
            )
            if assigned_ids != frozenset(raw_student_ids):
                raise errors.StudyPlanningAccessDenied(
                    "one or more students are not assigned to this counselor"
                )

            complete_ids = await self._repo.student_ids_with_complete_plan_range(
                session,
                student_ids=student_ids,
                creator_id=actor.user_id,
                range_start=range_start,
                range_end=range_end,
            )

        return StudentFuturePlanStatusQueryResult(
            future_days=self._future_plan_days,
            items=tuple(
                StudentFuturePlanStatusView(
                    student_id=student_id,
                    has_complete_future_plan=student_id in complete_ids,
                )
                for student_id in student_ids
            ),
        )

    async def list_own(
        self,
        actor: ActorContext,
        plan_dates: tuple[date, ...],
        source: domain.PlanSource = domain.PlanSource.SELF,
    ) -> tuple[PlanSummaryView, ...]:
        if not actor.is_student:
            raise errors.StudyPlanningAccessDenied(
                "only students may retrieve own study plans"
            )

        async with self._session_maker.begin() as session:
            creator_id = actor.user_id if source is domain.PlanSource.SELF else None
            plans = await self._repo.list_summaries_for_dates(
                session,
                student_id=domain.StudentId(actor.user_id),
                creator_id=creator_id,
                source=source,
                plan_dates=tuple(dict.fromkeys(plan_dates)),
            )

        return tuple(self._summary_view(plan) for plan in plans)

    async def list_for_student(
        self,
        actor: ActorContext,
        student_id: domain.StudentId,
        plan_dates: tuple[date, ...],
    ) -> tuple[PlanSummaryView, ...]:
        if not actor.is_counselor:
            raise errors.StudyPlanningAccessDenied(
                "a counselor or administrator account is required"
            )

        async with self._session_maker.begin() as session:
            await self._require_assignment(session, actor.user_id, student_id)
            plans = await self._repo.list_summaries_for_dates(
                session,
                student_id=student_id,
                creator_id=actor.user_id,
                source=domain.PlanSource.COUNSELOR,
                plan_dates=tuple(dict.fromkeys(plan_dates)),
            )

        return tuple(self._summary_view(plan) for plan in plans)

    async def get(self, actor: ActorContext, plan_id: domain.PlanId) -> PlanDetailView:
        async with self._session_maker.begin() as session:
            root = await self._repo.get_detail_root(session, plan_id)
            if root is None:
                raise errors.StudyPlanNotFound()

            if actor.user_id != root.creator_id:
                if (
                    root.source is domain.PlanSource.COUNSELOR
                    and actor.user_id == root.student_id
                    and actor.is_student
                ):
                    pass
                else:
                    raise errors.StudyPlanningAccessDenied()
            elif root.source is domain.PlanSource.COUNSELOR:
                if not actor.is_counselor:
                    raise errors.StudyPlanningAccessDenied()
                await self._require_assignment(session, actor.user_id, root.student_id)
            elif not actor.is_student:
                raise errors.StudyPlanningAccessDenied(
                    "only students may retrieve self study plans"
                )

            return self._detail_view(await self._repo.get_detail(session, root))

    @staticmethod
    def _detail_view(record: PlanDetailRecord) -> PlanDetailView:
        todos: list[PlanTodoView] = []
        todo_reports: dict[domain.PlanTodoId, CompletionReportView] = {}
        for todo_record in record.todos:
            if todo_record.kind is domain.TodoKind.WAKE_UP:
                if todo_record.scheduled_at is None:
                    raise domain.InvalidStudyPlan("wake-up todo detail is invalid")

                todos.append(
                    WakeUpTodoView(
                        todo_id=todo_record.todo_id,
                        kind=domain.TodoKind.WAKE_UP,
                        scheduled_at=todo_record.scheduled_at,
                    )
                )
            elif todo_record.kind is domain.TodoKind.SLEEP:
                if todo_record.scheduled_at is None:
                    raise domain.InvalidStudyPlan("sleep todo detail is invalid")

                todos.append(
                    SleepTodoView(
                        todo_id=todo_record.todo_id,
                        kind=domain.TodoKind.SLEEP,
                        scheduled_at=todo_record.scheduled_at,
                    )
                )
            elif todo_record.kind is domain.TodoKind.OTHER:
                if todo_record.text is None:
                    raise domain.InvalidStudyPlan("other todo detail is invalid")

                todos.append(
                    OtherTodoView(
                        todo_id=todo_record.todo_id,
                        kind=domain.TodoKind.OTHER,
                        text=todo_record.text,
                        scheduled_at=todo_record.scheduled_at,
                    )
                )
            else:
                raise domain.InvalidStudyPlan("todo kind is invalid")

            if todo_record.report is not None:
                todo_reports[todo_record.todo_id] = CompletionReportView(
                    completed=todo_record.report.completed,
                    note=todo_record.report.note,
                    updated_at=todo_record.report.updated_at,
                )

        blocks: list[PlanBlockView] = []
        activity_reports: dict[domain.PlanBlockId, CompletionReportView] = {}
        learning_reports: dict[domain.PlanBlockId, LearningReportView] = {}
        question_results: dict[domain.PlanBlockId, QuestionResultView] = {}
        for block_record in record.blocks:
            blocks.append(StudyPlanQueryService._detail_block_view(block_record))
            if block_record.activity_report is not None:
                activity_reports[block_record.block_id] = CompletionReportView(
                    completed=block_record.activity_report.completed,
                    note=block_record.activity_report.note,
                    updated_at=block_record.activity_report.updated_at,
                )
            if block_record.learning_report is not None:
                learning_reports[block_record.block_id] = LearningReportView(
                    note=block_record.learning_report.note,
                    incomplete_reason=block_record.learning_report.incomplete_reason,
                    incomplete_reason_other_note=(
                        block_record.learning_report.incomplete_reason_other_note
                    ),
                    updated_at=block_record.learning_report.updated_at,
                )
            if block_record.question_result is not None:
                result = block_record.question_result
                question_results[block_record.block_id] = QuestionResultView(
                    actual_question_count=result.actual_question_count,
                    wrong_question_count=result.wrong_question_count,
                    unanswered_question_count=result.unanswered_question_count,
                    correct_question_count=(
                        result.actual_question_count
                        - result.wrong_question_count
                        - result.unanswered_question_count
                    ),
                    wrong_reason=result.wrong_reason,
                    unanswered_reason=result.unanswered_reason,
                    wrong_reason_other_note=result.wrong_reason_other_note,
                    unanswered_reason_other_note=(result.unanswered_reason_other_note),
                    note=result.note,
                    completed=True,
                    updated_at=result.updated_at,
                )

        root = record.root
        return PlanDetailView(
            plan=PlanView(
                plan_id=root.plan_id,
                student_id=root.student_id,
                source=root.source,
                creator_id=root.creator_id,
                plan_date=root.plan_date,
                revision=root.revision,
                created_at=root.created_at,
                updated_at=root.updated_at,
                todos=tuple(todos),
                blocks=tuple(blocks),
            ),
            reports=PlanReportsView(
                todo_reports=todo_reports,
                activity_reports=activity_reports,
                learning_reports=learning_reports,
                question_results=question_results,
            ),
        )

    @staticmethod
    def _detail_block_view(record: PlanDetailBlockRecord) -> PlanBlockView:
        if record.kind is domain.BlockKind.ACTIVITY:
            if record.activity_type is None:
                raise domain.InvalidStudyPlan("activity block detail is invalid")
            return ActivityBlockView(
                block_id=record.block_id,
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.ACTIVITY,
                activity_type=record.activity_type,
                note=record.note,
            )
        if record.kind in (domain.BlockKind.STUDY, domain.BlockKind.REVIEW):
            if record.catalog_id is None or record.material is None:
                raise domain.InvalidStudyPlan("material block detail is invalid")
            if record.kind is domain.BlockKind.STUDY:
                return StudyBlockView(
                    block_id=record.block_id,
                    starts_at=record.starts_at,
                    ends_at=record.ends_at,
                    kind=domain.BlockKind.STUDY,
                    catalog_id=record.catalog_id,
                    material=record.material,
                    resource_ids=record.resource_ids,
                    note=record.note,
                )
            return ReviewBlockView(
                block_id=record.block_id,
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.REVIEW,
                catalog_id=record.catalog_id,
                material=record.material,
                resource_ids=record.resource_ids,
                note=record.note,
            )
        if record.kind is domain.BlockKind.VIDEO:
            if record.catalog_id is None:
                raise domain.InvalidStudyPlan("video block detail is invalid")
            return VideoBlockView(
                block_id=record.block_id,
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.VIDEO,
                catalog_id=record.catalog_id,
                instructor_ids=record.instructor_ids,
                note=record.note,
            )
        if record.kind is domain.BlockKind.QUESTIONS:
            if (
                record.catalog_id is None
                or record.question_type is None
                or record.question_mode is None
                or record.question_origin is None
            ):
                raise domain.InvalidStudyPlan("question block detail is invalid")
            return QuestionsBlockView(
                block_id=record.block_id,
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.QUESTIONS,
                catalog_id=record.catalog_id,
                question_type=record.question_type,
                question_mode=record.question_mode,
                question_origin=record.question_origin,
                suggested_question_count=record.suggested_question_count,
                resource_ids=record.resource_ids,
                note=record.note,
            )
        raise domain.InvalidStudyPlan("block kind is invalid")

    @staticmethod
    def _summary_view(record: PlanSummaryRecord) -> PlanSummaryView:
        return PlanSummaryView(
            plan_id=record.plan_id,
            plan_date=record.plan_date,
            source=record.source,
            blocks=tuple(
                StudyPlanQueryService._block_summary_view(block)
                for block in record.blocks
            ),
        )

    @staticmethod
    def _block_summary_view(record: PlanSummaryBlockRecord) -> PlanBlockSummaryView:
        if record.kind is domain.BlockKind.ACTIVITY:
            if record.activity_type is None:
                raise domain.InvalidStudyPlan(
                    "activity block summary detail is invalid"
                )
            return ActivityBlockSummaryView(
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.ACTIVITY,
                activity_type=record.activity_type,
            )
        if record.catalog_id is None:
            raise domain.InvalidStudyPlan("learning block catalog detail is invalid")
        return LearningBlockSummaryView(
            starts_at=record.starts_at,
            ends_at=record.ends_at,
            kind=record.kind,
            catalog_id=record.catalog_id,
        )

    async def _require_assignment(
        self,
        session: AsyncSession,
        counselor_id: UUID,
        student_id: domain.StudentId,
    ) -> None:
        if not await self._counselor_lookup.is_assigned(
            session,
            counselor_id=counselor_id,
            student_id=student_id,
        ):
            raise errors.StudyPlanningAccessDenied(
                "counselor is not assigned to this student"
            )
