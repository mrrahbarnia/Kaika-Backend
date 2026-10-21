from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    GamificationAchievementDefinitionModel,
    GamificationAchievementModel,
    GamificationActivatedReferralModel,
    GamificationCounselorStudentModel,
    GamificationDailyActivityModel,
    GamificationEventReceiptModel,
    GamificationProfileModel,
    # [v2] GamificationRecoveryModel,
    # [v2] GamificationRecoverySessionModel,
    # [v2] GamificationRestModel,
    GamificationStreakDayDecisionModel,
    GamificationStudySessionModel,
    GamificationXPTransactionModel,
)


class PostgresGamificationRepository:
    async def add_missing_achievement_definitions(
        self,
        session: AsyncSession,
        definitions: Sequence[domain.AchievementDefinition],
    ) -> int:
        if not definitions:
            return 0

        values: list[dict[Any, Any]] = [
            {
                GamificationAchievementDefinitionModel.role: definition.role,
                GamificationAchievementDefinitionModel.achievement_code: definition.code,
                GamificationAchievementDefinitionModel.level: definition.level,
                GamificationAchievementDefinitionModel.required_progress: definition.required_progress,
                GamificationAchievementDefinitionModel.reward_xp: definition.reward_xp,
                GamificationAchievementDefinitionModel.reward_frozen_days: definition.reward_frozen_days,
                GamificationAchievementDefinitionModel.enabled: definition.enabled,
            }
            for definition in definitions
        ]
        result = await session.execute(
            pg_insert(GamificationAchievementDefinitionModel)
            .values(values)
            .on_conflict_do_nothing()
            .returning(GamificationAchievementDefinitionModel.level)
        )
        return len(result.scalars().all())

    async def ensure_profile(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        role: domain.GamificationRole = domain.GamificationRole.STUDENT,
        max_frozen_days: int,
        at: datetime,
    ) -> None:
        statement = (
            pg_insert(GamificationProfileModel)
            .values(
                {
                    GamificationProfileModel.user_id: user_id,
                    GamificationProfileModel.role: role,
                    GamificationProfileModel.total_xp_half_units: 0,
                    GamificationProfileModel.level: 1,
                    GamificationProfileModel.streak_days: 0,
                    GamificationProfileModel.activated_invite_count: 0,
                    GamificationProfileModel.assigned_student_count: 0,
                    GamificationProfileModel.frozen_days: (
                        max_frozen_days
                        if role is domain.GamificationRole.STUDENT
                        else 0
                    ),
                    GamificationProfileModel.last_finalized_date: domain.streak_date(at)
                    - timedelta(days=1),
                    GamificationProfileModel.last_reconciled_date: domain.streak_date(
                        at
                    )
                    - timedelta(days=1),
                    GamificationProfileModel.created_at: at,
                    GamificationProfileModel.updated_at: at,
                }
            )
            .on_conflict_do_nothing(index_elements=[GamificationProfileModel.user_id])
        )
        await session.execute(statement)


    async def get_profile_by_id(
        self, session: AsyncSession, user_id: domain.UserId, db_lock: DBLock
    ) -> domain.UserGamification | None:
        statement = sa.select(GamificationProfileModel).where(
            GamificationProfileModel.user_id == user_id
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)

        model = await session.scalar(statement)

        if model is None:
            return None

        return await self._to_domain(session, model)

    async def get_xp_progress(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> tuple[int, int, domain.GamificationRole] | None:
        return (
            (
                await session.execute(
                    sa.select(
                        GamificationProfileModel.total_xp_half_units,
                        GamificationProfileModel.level,
                        GamificationProfileModel.role,
                    ).where(GamificationProfileModel.user_id == user_id)
                )
            )
            .tuples()
            .one_or_none()
        )


    async def update_profile(
        self, session: AsyncSession, profile: domain.UserGamification
    ) -> None:
        await session.execute(
            sa.update(GamificationProfileModel)
            .where(GamificationProfileModel.user_id == profile.user_id)
            .values(
                {
                    GamificationProfileModel.role: profile.role,
                    GamificationProfileModel.total_xp_half_units: profile.total_xp_half_units,
                    GamificationProfileModel.level: profile.level,
                    GamificationProfileModel.streak_days: profile.streak_days,
                    GamificationProfileModel.activated_invite_count: profile.activated_invite_count,
                    GamificationProfileModel.assigned_student_count: profile.assigned_student_count,
                    GamificationProfileModel.frozen_days: profile.frozen_days,
                    GamificationProfileModel.last_finalized_date: profile.last_finalized_date,
                    GamificationProfileModel.last_reconciled_date: profile.last_reconciled_date,
                    GamificationProfileModel.updated_at: profile.updated_at,
                }
            )
        )

        achievement_values: list[dict[Any, Any]] = [
            {
                GamificationAchievementModel.user_id: profile.user_id,
                GamificationAchievementModel.role: profile.role,
                GamificationAchievementModel.achievement_code: code,
                GamificationAchievementModel.achievement_level: level,
                GamificationAchievementModel.earned_at: earned_at,
            }
            for (code, level), earned_at in profile.earned_achievements.items()
        ]
        if achievement_values:
            await session.execute(
                pg_insert(GamificationAchievementModel)
                .values(achievement_values)
                .on_conflict_do_nothing()
            )


        # [v2] Rest & Recovery for streak - disabled for MVP
        # if profile.open_rest is not None:
        #     rest = profile.open_rest
        #     await session.execute(
        #         pg_insert(GamificationRestModel)
        #         .values(
        #             {
        #                 GamificationRestModel.id: rest.rest_id,
        #                 GamificationRestModel.user_id: profile.user_id,
        #                 GamificationRestModel.start_date: rest.start_date,
        #                 GamificationRestModel.end_date: rest.end_date,
        #                 GamificationRestModel.status: rest.status,
        #                 GamificationRestModel.created_at: rest.created_at,
        #             }
        #         )
        #         .on_conflict_do_update(
        #             index_elements=[GamificationRestModel.id],
        #             set_={GamificationRestModel.status: rest.status},
        #         )
        #     )
        #
        # if profile.open_recovery is not None:
        #     recovery = profile.open_recovery
        #     await session.execute(
        #         pg_insert(GamificationRecoveryModel)
        #         .values(
        #             {
        #                 GamificationRecoveryModel.id: recovery.challenge_id,
        #                 GamificationRecoveryModel.user_id: profile.user_id,
        #                 GamificationRecoveryModel.challenge_code: recovery.code,
        #                 GamificationRecoveryModel.status: recovery.status,
        #                 GamificationRecoveryModel.recoverable_streak: recovery.recoverable_streak,
        #                 GamificationRecoveryModel.progress: recovery.progress,
        #                 GamificationRecoveryModel.offered_at: recovery.offered_at,
        #                 GamificationRecoveryModel.acceptance_deadline: recovery.acceptance_deadline,
        #                 GamificationRecoveryModel.accepted_at: recovery.accepted_at,
        #                 GamificationRecoveryModel.completion_deadline: recovery.completion_deadline,
        #                 GamificationRecoveryModel.completed_at: recovery.completed_at,
        #             }
        #         )
        #         .on_conflict_do_update(
        #             index_elements=[GamificationRecoveryModel.id],
        #             set_={
        #                 GamificationRecoveryModel.status: recovery.status,
        #                 GamificationRecoveryModel.progress: recovery.progress,
        #                 GamificationRecoveryModel.accepted_at: recovery.accepted_at,
        #                 GamificationRecoveryModel.completion_deadline: recovery.completion_deadline,
        #                 GamificationRecoveryModel.completed_at: recovery.completed_at,
        #             },
        #         )
        #     )

    async def add_receipt(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        handler_name: str,
        processed_at: datetime,
    ) -> bool:
        result = await session.execute(
            pg_insert(GamificationEventReceiptModel)
            .values(
                {
                    GamificationEventReceiptModel.event_id: event_id,
                    GamificationEventReceiptModel.handler_name: handler_name,
                    GamificationEventReceiptModel.processed_at: processed_at,
                }
            )
            .on_conflict_do_nothing()
            .returning(GamificationEventReceiptModel.event_id)
        )
        return result.scalar_one_or_none() is not None

    async def add_activated_referral(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        inviter_user_id: domain.UserId,
        invitee_user_id: domain.UserId,
        activated_at: datetime,
    ) -> bool:
        result = await session.execute(
            pg_insert(GamificationActivatedReferralModel)
            .values(
                {
                    GamificationActivatedReferralModel.invitee_user_id: invitee_user_id,
                    GamificationActivatedReferralModel.inviter_user_id: inviter_user_id,
                    GamificationActivatedReferralModel.source_event_id: event_id,
                    GamificationActivatedReferralModel.activated_at: activated_at,
                }
            )
            .on_conflict_do_nothing()
            .returning(GamificationActivatedReferralModel.invitee_user_id)
        )
        return result.scalar_one_or_none() is not None

    async def add_counselor_student(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        counselor_id: domain.UserId,
        student_id: domain.UserId,
        assigned_at: datetime,
    ) -> bool:
        statement = (
            pg_insert(GamificationCounselorStudentModel)
            .values(
                {
                    GamificationCounselorStudentModel.counselor_id: counselor_id,
                    GamificationCounselorStudentModel.student_id: student_id,
                    GamificationCounselorStudentModel.source_event_id: event_id,
                    GamificationCounselorStudentModel.assigned_at: assigned_at,
                }
            )
            .on_conflict_do_nothing()
            .returning(GamificationCounselorStudentModel.counselor_id)
        )
        result = await session.execute(statement)
        return result.scalar_one_or_none() is not None

    async def achievement_definitions(
        self,
        session: AsyncSession,
        *,
        role: domain.GamificationRole | None = None,
        code: domain.AchievementCode | None = None,
    ) -> tuple[domain.AchievementDefinition, ...]:
        statement = sa.select(GamificationAchievementDefinitionModel).order_by(
            GamificationAchievementDefinitionModel.role,
            GamificationAchievementDefinitionModel.achievement_code,
            GamificationAchievementDefinitionModel.level,
        )
        if role is not None:
            statement = statement.where(
                GamificationAchievementDefinitionModel.role == role
            )
        if code is not None:
            statement = statement.where(
                GamificationAchievementDefinitionModel.achievement_code == code
            )
        models = (await session.scalars(statement)).all()
        return tuple(
            domain.AchievementDefinition(
                role=model.role,
                code=model.achievement_code,
                level=model.level,
                required_progress=model.required_progress,
                reward_xp=model.reward_xp,
                reward_frozen_days=model.reward_frozen_days,
                enabled=model.enabled,
            )
            for model in models
        )

    async def add_xp_transaction(
        self,
        session: AsyncSession,
        *,
        transaction_id: domain.XPTransactionId,
        user_id: domain.UserId,
        amount_half_units: int,
        reason: str,
        source_key: str,
        occurred_at: datetime,
    ) -> bool:
        result = await session.execute(
            pg_insert(GamificationXPTransactionModel)
            .values(
                {
                    GamificationXPTransactionModel.id: transaction_id,
                    GamificationXPTransactionModel.user_id: user_id,
                    GamificationXPTransactionModel.amount_half_units: amount_half_units,
                    GamificationXPTransactionModel.reason: reason,
                    GamificationXPTransactionModel.source_key: source_key,
                    GamificationXPTransactionModel.occurred_at: occurred_at,
                }
            )
            .on_conflict_do_nothing()
            .returning(GamificationXPTransactionModel.id)
        )
        return result.scalar_one_or_none() is not None

    async def add_study_session(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        session_id: domain.SessionId,
        user_id: domain.UserId,
        started_at: datetime,
        completed_at: datetime,
    ) -> bool:
        result = await session.execute(
            pg_insert(GamificationStudySessionModel)
            .values(
                {
                    GamificationStudySessionModel.session_id: session_id,
                    GamificationStudySessionModel.user_id: user_id,
                    GamificationStudySessionModel.source_event_id: event_id,
                    GamificationStudySessionModel.started_at: started_at,
                    GamificationStudySessionModel.completed_at: completed_at,
                }
            )
            .on_conflict_do_nothing()
            .returning(GamificationStudySessionModel.session_id)
        )
        return result.scalar_one_or_none() is not None

    async def add_daily_seconds(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        activity_date: date,
        seconds: int,
        at: datetime,
    ) -> int:
        result = await session.execute(
            pg_insert(GamificationDailyActivityModel)
            .values(
                {
                    GamificationDailyActivityModel.user_id: user_id,
                    GamificationDailyActivityModel.activity_date: activity_date,
                    GamificationDailyActivityModel.studied_seconds: seconds,
                    GamificationDailyActivityModel.updated_at: at,
                }
            )
            .on_conflict_do_update(
                index_elements=[
                    GamificationDailyActivityModel.user_id,
                    GamificationDailyActivityModel.activity_date,
                ],
                set_={
                    GamificationDailyActivityModel.studied_seconds: GamificationDailyActivityModel.studied_seconds
                    + seconds,
                    GamificationDailyActivityModel.updated_at: at,
                },
            )
            .returning(GamificationDailyActivityModel.studied_seconds)
        )
        return int(result.scalar_one())

    async def daily_seconds(
        self, session: AsyncSession, *, user_id: domain.UserId, activity_date: date
    ) -> int:
        value = await session.scalar(
            sa.select(GamificationDailyActivityModel.studied_seconds).where(
                GamificationDailyActivityModel.user_id == user_id,
                GamificationDailyActivityModel.activity_date == activity_date,
            )
        )
        return int(value or 0)

    async def add_streak_qualification(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        activity_date: date,
        source_code: domain.ActivitySourceCode,
        source_key: str,
        qualified_at: datetime,
    ) -> bool:
        result = await session.execute(
            pg_insert(GamificationStreakDayDecisionModel)
            .values(
                {
                    GamificationStreakDayDecisionModel.user_id: user_id,
                    GamificationStreakDayDecisionModel.activity_date: activity_date,
                    GamificationStreakDayDecisionModel.status: domain.StreakDayStatus.QUALIFIED_PENDING,
                    GamificationStreakDayDecisionModel.source_code: source_code,
                    GamificationStreakDayDecisionModel.source_key: source_key,
                    GamificationStreakDayDecisionModel.qualified_at: qualified_at,
                    GamificationStreakDayDecisionModel.resolved_at: None,
                    GamificationStreakDayDecisionModel.finalized_at: None,
                }
            )
            .on_conflict_do_nothing()
            .returning(GamificationStreakDayDecisionModel.activity_date)
        )
        return result.scalar_one_or_none() is not None

    async def get_streak_day_decision(
        self, session: AsyncSession, *, user_id: domain.UserId, activity_date: date
    ) -> domain.StreakDayDecision | None:
        model = await session.scalar(
            sa.select(GamificationStreakDayDecisionModel).where(
                GamificationStreakDayDecisionModel.user_id == user_id,
                GamificationStreakDayDecisionModel.activity_date == activity_date,
            )
        )
        if model is None:
            return None
        return domain.StreakDayDecision(
            activity_date=model.activity_date,
            status=model.status,
            source_code=model.source_code,
            source_key=model.source_key,
            qualified_at=model.qualified_at,
            resolved_at=model.resolved_at,
            finalized_at=model.finalized_at,
        )

    async def resolve_streak_day(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        activity_date: date,
        status: domain.StreakDayStatus,
        resolved_at: datetime,
    ) -> None:
        await session.execute(
            pg_insert(GamificationStreakDayDecisionModel)
            .values(
                {
                    GamificationStreakDayDecisionModel.user_id: user_id,
                    GamificationStreakDayDecisionModel.activity_date: activity_date,
                    GamificationStreakDayDecisionModel.status: status,
                    GamificationStreakDayDecisionModel.source_code: None,
                    GamificationStreakDayDecisionModel.source_key: None,
                    GamificationStreakDayDecisionModel.qualified_at: None,
                    GamificationStreakDayDecisionModel.resolved_at: resolved_at,
                    GamificationStreakDayDecisionModel.finalized_at: None,
                }
            )
            .on_conflict_do_update(
                index_elements=[
                    GamificationStreakDayDecisionModel.user_id,
                    GamificationStreakDayDecisionModel.activity_date,
                ],
                set_={
                    GamificationStreakDayDecisionModel.status: status,
                    GamificationStreakDayDecisionModel.resolved_at: resolved_at,
                },
            )
        )

    async def finalize_streak_day(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        activity_date: date,
        finalized_at: datetime,
    ) -> None:
        await session.execute(
            sa.update(GamificationStreakDayDecisionModel)
            .where(
                GamificationStreakDayDecisionModel.user_id == user_id,
                GamificationStreakDayDecisionModel.activity_date == activity_date,
            )
            .values({GamificationStreakDayDecisionModel.finalized_at: finalized_at})
        )

    # [v2] Rest & Recovery for streak - disabled for MVP
    # async def previous_rest_start(
    #     self, session: AsyncSession, user_id: domain.UserId
    # ) -> date | None:
    #     value = await session.scalar(
    #         sa.select(GamificationRestModel.start_date)
    #         .where(GamificationRestModel.user_id == user_id)
    #         .order_by(GamificationRestModel.start_date.desc())
    #         .limit(1)
    #     )
    #     return value
    #
    # async def rest_covers(
    #     self, session: AsyncSession, *, user_id: domain.UserId, day: date
    # ) -> bool:
    #     return bool(
    #         await session.scalar(
    #             sa.select(sa.literal(True)).where(
    #                 sa.exists().where(
    #                     GamificationRestModel.user_id == user_id,
    #                     GamificationRestModel.start_date <= day,
    #                     GamificationRestModel.end_date >= day,
    #                 )
    #             )
    #         )
    #     )
    #
    # async def recovery_covers(
    #     self, session: AsyncSession, *, user_id: domain.UserId, day: date
    # ) -> bool:
    #     day_start = domain.streak_day_start_utc(day)
    #     day_end = domain.streak_day_start_utc(day + timedelta(days=1))
    #     return bool(
    #         await session.scalar(
    #             sa.select(sa.literal(True)).where(
    #                 sa.exists().where(
    #                     GamificationRecoveryModel.user_id == user_id,
    #                     GamificationRecoveryModel.offered_at < day_end,
    #                     sa.func.coalesce(
    #                         GamificationRecoveryModel.completed_at,
    #                         GamificationRecoveryModel.completion_deadline,
    #                         GamificationRecoveryModel.acceptance_deadline,
    #                     )
    #                     >= day_start,
    #                 )
    #             )
    #         )
    #     )
    #
    # async def add_recovery_session(
    #     self,
    #     session: AsyncSession,
    #     *,
    #     challenge_id: domain.RecoveryChallengeId,
    #     session_id: domain.SessionId,
    #     completed_at: datetime,
    #     duration_seconds: int,
    # ) -> bool:
    #     result = await session.execute(
    #         pg_insert(GamificationRecoverySessionModel)
    #         .values(
    #             {
    #                 GamificationRecoverySessionModel.challenge_id: challenge_id,
    #                 GamificationRecoverySessionModel.session_id: session_id,
    #                 GamificationRecoverySessionModel.completed_at: completed_at,
    #                 GamificationRecoverySessionModel.duration_seconds: duration_seconds,
    #             }
    #         )
    #         .on_conflict_do_nothing()
    #         .returning(GamificationRecoverySessionModel.session_id)
    #     )
    #     return result.scalar_one_or_none() is not None

    async def due_user_ids(
        self, session: AsyncSession, *, before: date, limit: int
    ) -> tuple[domain.UserId, ...]:
        values = await session.scalars(
            sa.select(GamificationProfileModel.user_id)
            .where(
                GamificationProfileModel.role == domain.GamificationRole.STUDENT,
                GamificationProfileModel.last_finalized_date < before,
            )
            .order_by(
                GamificationProfileModel.last_finalized_date,
                GamificationProfileModel.user_id,
            )
            .limit(limit)
        )
        return tuple(domain.UserId(item) for item in values)


    async def _to_domain(
        self, session: AsyncSession, model: GamificationProfileModel
    ) -> domain.UserGamification:
        achievement_rows = (
            await session.scalars(
                sa.select(GamificationAchievementModel).where(
                    GamificationAchievementModel.user_id == model.user_id
                )
            )
        ).all()

        # [v2] Rest & Recovery for streak - disabled for MVP
        # rest_model = await session.scalar(
        #     sa.select(GamificationRestModel)
        #     .where(
        #         sa.and_(
        #             GamificationRestModel.user_id == model.user_id,
        #             GamificationRestModel.status.in_(
        #                 (domain.RestStatus.SCHEDULED, domain.RestStatus.ACTIVE)
        #             ),
        #         )
        #     )
        #     .limit(1)
        # )
        #
        # recovery_model = await session.scalar(
        #     sa.select(GamificationRecoveryModel)
        #     .where(
        #         sa.and_(
        #             GamificationRecoveryModel.user_id == model.user_id,
        #             GamificationRecoveryModel.status.in_(
        #                 (domain.RecoveryStatus.OFFERED, domain.RecoveryStatus.ACTIVE)
        #             ),
        #         )
        #     )
        #     .limit(1)
        # )

        achievements = tuple(
            domain.EarnedAchievement(
                code=row.achievement_code,
                level=row.achievement_level,
                earned_at=row.earned_at,
            )
            for row in achievement_rows
        )

        # [v2] Rest & Recovery for streak - disabled for MVP
        # rest = (
        #     domain.PlannedRest(
        #         rest_id=domain.RestId(rest_model.id),
        #         start_date=rest_model.start_date,
        #         end_date=rest_model.end_date,
        #         status=rest_model.status,
        #         created_at=rest_model.created_at,
        #     )
        #     if rest_model is not None
        #     else None
        # )
        #
        # recovery = (
        #     domain.RecoveryChallenge(
        #         challenge_id=domain.RecoveryChallengeId(recovery_model.id),
        #         code=recovery_model.challenge_code,
        #         status=recovery_model.status,
        #         recoverable_streak=recovery_model.recoverable_streak,
        #         offered_at=recovery_model.offered_at,
        #         acceptance_deadline=recovery_model.acceptance_deadline,
        #         accepted_at=recovery_model.accepted_at,
        #         completion_deadline=recovery_model.completion_deadline,
        #         completed_at=recovery_model.completed_at,
        #         progress=recovery_model.progress,
        #     )
        #     if recovery_model is not None
        #     else None
        # )

        return domain.UserGamification.rehydrate(
            user_id=model.user_id,
            role=model.role,
            total_xp_half_units=model.total_xp_half_units,
            level=model.level,
            streak_days=model.streak_days,
            activated_invite_count=model.activated_invite_count,
            assigned_student_count=model.assigned_student_count,
            frozen_days=model.frozen_days,
            last_finalized_date=model.last_finalized_date,
            last_reconciled_date=model.last_reconciled_date,
            created_at=model.created_at,
            updated_at=model.updated_at,
            achievements=achievements,
            # [v2] open_rest=rest,
            # [v2] open_recovery=recovery,
        )
