from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup

from .. import domain
from ..infra import PlanSummaryBlockRecord, PlanSummaryRecord, StudyPlanRepo
from . import errors
from .models import (
    ActivityBlockSummaryView,
    ActorContext,
    LearningBlockSummaryView,
    PlanBlockSummaryView,
    PlanSummaryView,
    PlanView,
    QuestionReportBlockSummaryView,
    to_plan_view,
)


class StudyPlanQueryService:
    def __init__(
        self,
        *,
        repo: StudyPlanRepo,
        counselor_lookup: CounselorAssignmentLookup,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._counselor_lookup = counselor_lookup
        self._session_maker = session_maker

    async def list_own(
        self, actor: ActorContext, plan_dates: tuple[date, ...]
    ) -> tuple[PlanSummaryView, ...]:
        if not actor.is_student:
            raise errors.StudyPlanningAccessDenied("a student account is required")

        async with self._session_maker.begin() as session:
            plans = await self._repo.list_summaries_for_dates(
                session,
                student_id=domain.StudentId(actor.user_id),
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
            raise errors.StudyPlanningAccessDenied("a counselor account is required")

        async with self._session_maker.begin() as session:
            await self._require_assignment(session, actor.user_id, student_id)
            plans = await self._repo.list_summaries_for_dates(
                session,
                student_id=student_id,
                plan_dates=tuple(dict.fromkeys(plan_dates)),
            )

        return tuple(self._summary_view(plan) for plan in plans)

    async def get(self, actor: ActorContext, plan_id: domain.PlanId) -> PlanView:
        async with self._session_maker.begin() as session:
            plan = await self._repo.get_by_id(session, plan_id)
            if plan is None:
                raise errors.StudyPlanNotFound()

            if (actor.is_student) and (actor.user_id == plan.student_id):
                return to_plan_view(plan)

            if actor.is_counselor:
                await self._require_assignment(session, actor.user_id, plan.student_id)
                return to_plan_view(plan)

            raise errors.StudyPlanningAccessDenied()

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
            return ActivityBlockSummaryView(
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.ACTIVITY,
            )
        if record.kind is domain.BlockKind.QUESTION_REPORT:
            return QuestionReportBlockSummaryView(
                starts_at=record.starts_at,
                ends_at=record.ends_at,
                kind=domain.BlockKind.QUESTION_REPORT,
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
