from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup

from .. import domain
from ..infra import StudyPlanRepo
from . import errors
from .models import (
    ActivityBlockView,
    ActorContext,
    PlanBlockView,
    PlanView,
    StudyBlockView,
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
        self, actor: ActorContext, plan_date: date
    ) -> tuple[PlanView, ...]:
        if not actor.is_student:
            raise errors.StudyPlanningAccessDenied("a student account is required")
        async with self._session_maker.begin() as session:
            plans = await self._repo.list_for_date(
                session,
                student_id=domain.StudentId(actor.user_id),
                plan_date=plan_date,
            )
        return tuple(self._view(plan) for plan in plans)

    async def list_for_student(
        self,
        actor: ActorContext,
        student_id: domain.StudentId,
        plan_date: date,
    ) -> tuple[PlanView, ...]:
        if not actor.is_counselor:
            raise errors.StudyPlanningAccessDenied("a counselor account is required")
        async with self._session_maker.begin() as session:
            await self._require_assignment(session, actor.user_id, student_id)
            plans = await self._repo.list_for_date(
                session, student_id=student_id, plan_date=plan_date
            )
        return tuple(self._view(plan) for plan in plans)

    async def get(self, actor: ActorContext, plan_id: domain.PlanId) -> PlanView:
        async with self._session_maker.begin() as session:
            plan = await self._repo.get_by_id(session, plan_id)
            if plan is None:
                raise errors.StudyPlanNotFound()
            if actor.is_student and actor.user_id == plan.student_id:
                return self._view(plan)
            if actor.is_counselor:
                await self._require_assignment(session, actor.user_id, plan.student_id)
                return self._view(plan)
            raise errors.StudyPlanningAccessDenied()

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

    @staticmethod
    def _view(plan: domain.StudyPlan) -> PlanView:
        wake_local = plan.wake_at.astimezone(domain.TEHRAN)
        sleep_local = plan.sleep_at.astimezone(domain.TEHRAN)
        return PlanView(
            plan_id=plan.plan_id,
            student_id=plan.student_id,
            source=plan.source,
            creator_id=plan.creator_id,
            plan_date=plan.plan_date,
            timezone=plan.timezone,
            wake_at=plan.wake_at,
            sleep_at=plan.sleep_at,
            wake_time=wake_local.time().replace(tzinfo=None),
            sleep_time=sleep_local.time().replace(tzinfo=None),
            revision=plan.revision,
            created_at=plan.created_at,
            updated_at=plan.updated_at,
            blocks=tuple(StudyPlanQueryService._block_view(block) for block in plan.blocks),
        )

    @staticmethod
    def _block_view(block: domain.PlanBlock) -> PlanBlockView:
        start_time = block.starts_at.astimezone(domain.TEHRAN).time().replace(tzinfo=None)
        end_time = block.ends_at.astimezone(domain.TEHRAN).time().replace(tzinfo=None)
        if isinstance(block, domain.ActivityBlock):
            return ActivityBlockView(
                block_id=block.block_id,
                starts_at=block.starts_at,
                ends_at=block.ends_at,
                start_time=start_time,
                end_time=end_time,
                kind=domain.BlockKind.ACTIVITY,
                activity_type=block.activity_type,
                note=block.note,
            )
        return StudyBlockView(
            block_id=block.block_id,
            starts_at=block.starts_at,
            ends_at=block.ends_at,
            start_time=start_time,
            end_time=end_time,
            kind=domain.BlockKind.STUDY,
            catalog_id=block.catalog_id,
            study_method=block.study_method,
            study_material=block.study_material,
            question_type=block.question_type,
        )
