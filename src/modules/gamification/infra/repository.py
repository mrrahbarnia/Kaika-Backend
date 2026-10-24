from collections.abc import Sequence
from dataclasses import dataclass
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
    GamificationCounselorProfileModel,
    GamificationCounselorStudentModel,
    GamificationDailyActivityModel,
    GamificationEventReceiptModel,
    GamificationProfileModel,
    # [v2] GamificationRecoveryModel,
    # [v2] GamificationRecoverySessionModel,
    # [v2] GamificationRestModel,
    GamificationStreakDayDecisionModel,
    GamificationStudentProfileModel,
    GamificationStudySessionModel,
    GamificationXPTransactionModel,
)


@dataclass(frozen=True, kw_only=True)
class ProgressProjection:
    role: domain.GamificationRole
    level: int
    total_xp_half_units: int
    streak_days: int | None
    longest_streak_days: int | None
    frozen_days: int | None
    current_student_count: int | None
    peak_student_count: int | None
    total_study_seconds: int | None = None
    registered_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class AchievementsProjection:
    role: domain.GamificationRole
    streak_days: int
    activated_invite_count: int
    peak_student_count: int
    earned_achievements: frozenset[tuple[domain.AchievementCode, int]]


class PostgresGamificationRepository:
    async def add_missing_achievement_definitions(
        self,
        session: AsyncSession,
        definitions: Sequence[domain.AchievementDefinition],
    ) -> int:
        """
        INSERT INTO gamification_achievement_definitions (role, achievement_code, level, required_progress, reward_xp, reward_frozen_days, enabled)
        VALUES (:role, :achievement_code, :level, :required_progress, :reward_xp, :reward_frozen_days, :enabled), ...
        ON CONFLICT DO NOTHING
        RETURNING gamification_achievement_definitions.level;
        """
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
        """
        INSERT INTO gamification_profiles (user_id, role, total_xp_half_units, level, activated_invite_count, created_at, updated_at)
        VALUES (:user_id, :role, 0, 1, 0, :at, :at)
        ON CONFLICT (user_id) DO NOTHING;

        -- If STUDENT:
        INSERT INTO gamification_student_profiles (user_id, streak_days, longest_streak_days, frozen_days, total_study_seconds, last_finalized_date, last_reconciled_date)
        VALUES (:user_id, 0, 0, :max_frozen_days, 0, :last_finalized_date, :last_reconciled_date)
        ON CONFLICT (user_id) DO NOTHING;

        -- If COUNSELOR:
        INSERT INTO gamification_counselor_profiles (user_id, current_student_count, peak_student_count)
        VALUES (:user_id, 0, 0)
        ON CONFLICT (user_id) DO NOTHING;
        """
        statement = (
            pg_insert(GamificationProfileModel)
            .values(
                {
                    GamificationProfileModel.user_id: user_id,
                    GamificationProfileModel.role: role,
                    GamificationProfileModel.total_xp_half_units: 0,
                    GamificationProfileModel.level: 1,
                    GamificationProfileModel.activated_invite_count: 0,
                    GamificationProfileModel.created_at: at,
                    GamificationProfileModel.updated_at: at,
                }
            )
            .on_conflict_do_nothing(index_elements=[GamificationProfileModel.user_id])
        )
        await session.execute(statement)

        if role is domain.GamificationRole.STUDENT:
            student_statement = (
                pg_insert(GamificationStudentProfileModel)
                .values(
                    {
                        GamificationStudentProfileModel.user_id: user_id,
                        GamificationStudentProfileModel.streak_days: 0,
                        GamificationStudentProfileModel.longest_streak_days: 0,
                        GamificationStudentProfileModel.frozen_days: max_frozen_days,
                        GamificationStudentProfileModel.total_study_seconds: 0,
                        GamificationStudentProfileModel.last_finalized_date: (
                            domain.streak_date(at) - timedelta(days=1)
                        ),
                        GamificationStudentProfileModel.last_reconciled_date: (
                            domain.streak_date(at) - timedelta(days=1)
                        ),
                    }
                )
                .on_conflict_do_nothing(
                    index_elements=[GamificationStudentProfileModel.user_id]
                )
            )
            await session.execute(student_statement)

        elif role is domain.GamificationRole.COUNSELOR:
            counselor_statement = (
                pg_insert(GamificationCounselorProfileModel)
                .values(
                    {
                        GamificationCounselorProfileModel.user_id: user_id,
                        GamificationCounselorProfileModel.current_student_count: 0,
                        GamificationCounselorProfileModel.peak_student_count: 0,
                    }
                )
                .on_conflict_do_nothing(
                    index_elements=[GamificationCounselorProfileModel.user_id]
                )
            )
            await session.execute(counselor_statement)

    async def get_profile_by_id(
        self, session: AsyncSession, user_id: domain.UserId, db_lock: DBLock
    ) -> domain.UserGamification | None:
        """
        [SELECT set_config('lock_timeout', :timeout, true);]

        SELECT
            gamification_profiles.*,
            gamification_student_profiles.*,
            gamification_counselor_profiles.*
        FROM gamification_profiles
        LEFT OUTER JOIN gamification_student_profiles
            ON gamification_student_profiles.user_id = gamification_profiles.user_id
        LEFT OUTER JOIN gamification_counselor_profiles
            ON gamification_counselor_profiles.user_id = gamification_profiles.user_id
        WHERE gamification_profiles.user_id = :user_id
        [FOR UPDATE OF gamification_profiles SKIP LOCKED];

        SELECT * FROM gamification_achievements WHERE user_id = :user_id;
        """
        statement = (
            sa.select(
                GamificationProfileModel,
                GamificationStudentProfileModel,
                GamificationCounselorProfileModel,
            )
            .outerjoin(
                GamificationStudentProfileModel,
                GamificationStudentProfileModel.user_id
                == GamificationProfileModel.user_id,
            )
            .outerjoin(
                GamificationCounselorProfileModel,
                GamificationCounselorProfileModel.user_id
                == GamificationProfileModel.user_id,
            )
            .where(GamificationProfileModel.user_id == user_id)
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
            statement = statement.with_for_update(
                of=GamificationProfileModel, skip_locked=db_lock.skip_locked
            )

        row = (await session.execute(statement)).tuples().one_or_none()

        if row is None:
            return None

        base_model, student_model, counselor_model = row
        return await self._to_domain(
            session, base_model, student_model, counselor_model
        )

    async def get_xp_progress(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> tuple[int, int, domain.GamificationRole] | None:
        """
        SELECT total_xp_half_units, level, role
        FROM gamification_profiles
        WHERE user_id = :user_id;
        """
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

    async def get_progress_projection(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> ProgressProjection | None:
        """
        SELECT
            gamification_profiles.role,
            gamification_profiles.level,
            gamification_profiles.total_xp_half_units,
            gamification_student_profiles.streak_days,
            gamification_student_profiles.longest_streak_days,
            gamification_student_profiles.frozen_days,
            gamification_counselor_profiles.current_student_count,
            gamification_counselor_profiles.peak_student_count,
            gamification_student_profiles.total_study_seconds,
            gamification_profiles.created_at
        FROM gamification_profiles
        LEFT OUTER JOIN gamification_student_profiles
            ON gamification_student_profiles.user_id = gamification_profiles.user_id
        LEFT OUTER JOIN gamification_counselor_profiles
            ON gamification_counselor_profiles.user_id = gamification_profiles.user_id
        WHERE gamification_profiles.user_id = :user_id;
        """
        statement = (
            sa.select(
                GamificationProfileModel.role,
                GamificationProfileModel.level,
                GamificationProfileModel.total_xp_half_units,
                sa.Nullable(GamificationStudentProfileModel.streak_days),
                sa.Nullable(GamificationStudentProfileModel.longest_streak_days),
                sa.Nullable(GamificationStudentProfileModel.frozen_days),
                sa.Nullable(GamificationCounselorProfileModel.current_student_count),
                sa.Nullable(GamificationCounselorProfileModel.peak_student_count),
                sa.Nullable(GamificationStudentProfileModel.total_study_seconds),
                GamificationProfileModel.created_at,
            )
            .outerjoin(
                GamificationStudentProfileModel,
                GamificationStudentProfileModel.user_id
                == GamificationProfileModel.user_id,
            )
            .outerjoin(
                GamificationCounselorProfileModel,
                GamificationCounselorProfileModel.user_id
                == GamificationProfileModel.user_id,
            )
            .where(GamificationProfileModel.user_id == user_id)
        )
        row = (await session.execute(statement)).tuples().one_or_none()
        if row is None:
            return None

        (
            role,
            level,
            total_xp_half_units,
            streak_days,
            longest_streak_days,
            frozen_days,
            current_student_count,
            peak_student_count,
            total_study_seconds,
            created_at,
        ) = row

        is_student = role is domain.GamificationRole.STUDENT
        return ProgressProjection(
            role=role,
            level=level,
            total_xp_half_units=total_xp_half_units,
            streak_days=streak_days if is_student else None,
            longest_streak_days=longest_streak_days if is_student else None,
            frozen_days=frozen_days if is_student else None,
            current_student_count=current_student_count if not is_student else None,
            peak_student_count=peak_student_count if not is_student else None,
            total_study_seconds=total_study_seconds if is_student else None,
            registered_at=created_at if not is_student else None,
        )

    async def get_role(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> domain.GamificationRole | None:
        """
        SELECT role FROM gamification_profiles WHERE user_id = :user_id;
        """
        statement = sa.select(GamificationProfileModel.role).where(
            GamificationProfileModel.user_id == user_id
        )
        role = (await session.execute(statement)).scalar_one_or_none()
        return domain.GamificationRole(role) if role is not None else None

    async def get_achievements_projection(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> AchievementsProjection | None:
        """
        SELECT
            gamification_profiles.role,
            gamification_profiles.activated_invite_count,
            gamification_student_profiles.streak_days,
            gamification_counselor_profiles.peak_student_count
        FROM gamification_profiles
        LEFT OUTER JOIN gamification_student_profiles
            ON gamification_student_profiles.user_id = gamification_profiles.user_id
        LEFT OUTER JOIN gamification_counselor_profiles
            ON gamification_counselor_profiles.user_id = gamification_profiles.user_id
        WHERE gamification_profiles.user_id = :user_id;

        SELECT achievement_code, achievement_level
        FROM gamification_achievements
        WHERE user_id = :user_id;
        """
        statement = (
            sa.select(
                GamificationProfileModel.role,
                GamificationProfileModel.activated_invite_count,
                sa.Nullable(GamificationStudentProfileModel.streak_days),
                sa.Nullable(GamificationCounselorProfileModel.peak_student_count),
            )
            .outerjoin(
                GamificationStudentProfileModel,
                GamificationStudentProfileModel.user_id
                == GamificationProfileModel.user_id,
            )
            .outerjoin(
                GamificationCounselorProfileModel,
                GamificationCounselorProfileModel.user_id
                == GamificationProfileModel.user_id,
            )
            .where(GamificationProfileModel.user_id == user_id)
        )
        row = (await session.execute(statement)).tuples().one_or_none()
        if row is None:
            return None

        role, activated_invite_count, streak_days, peak_student_count = row

        achievement_rows = (
            (
                await session.execute(
                    sa.select(
                        GamificationAchievementModel.achievement_code,
                        GamificationAchievementModel.achievement_level,
                    ).where(GamificationAchievementModel.user_id == user_id)
                )
            )
            .tuples()
            .all()
        )

        earned = frozenset((code, level) for code, level in achievement_rows)

        return AchievementsProjection(
            role=role,
            streak_days=streak_days if streak_days is not None else 0,
            activated_invite_count=activated_invite_count,
            peak_student_count=peak_student_count
            if peak_student_count is not None
            else 0,
            earned_achievements=earned,
        )

    async def update_profile(
        self, session: AsyncSession, profile: domain.UserGamification
    ) -> None:
        """
        UPDATE gamification_profiles
        SET role = :role,
            total_xp_half_units = :total_xp_half_units,
            level = :level,
            activated_invite_count = :activated_invite_count,
            updated_at = :updated_at
        WHERE user_id = :user_id;

        -- If STUDENT:
        UPDATE gamification_student_profiles
        SET streak_days = :streak_days,
            longest_streak_days = :longest_streak_days,
            frozen_days = :frozen_days,
            total_study_seconds = :total_study_seconds,
            last_finalized_date = :last_finalized_date,
            last_reconciled_date = :last_reconciled_date
        WHERE user_id = :user_id;

        -- If COUNSELOR:
        UPDATE gamification_counselor_profiles
        SET current_student_count = :current_student_count,
            peak_student_count = :peak_student_count
        WHERE user_id = :user_id;

        -- If achievements:
        INSERT INTO gamification_achievements (user_id, role, achievement_code, achievement_level, earned_at)
        VALUES (:user_id, :role, :code, :level, :earned_at), ...
        ON CONFLICT DO NOTHING;
        """
        await session.execute(
            sa.update(GamificationProfileModel)
            .where(GamificationProfileModel.user_id == profile.user_id)
            .values(
                {
                    GamificationProfileModel.role: profile.role,
                    GamificationProfileModel.total_xp_half_units: profile.total_xp_half_units,
                    GamificationProfileModel.level: profile.level,
                    GamificationProfileModel.activated_invite_count: profile.activated_invite_count,
                    GamificationProfileModel.updated_at: profile.updated_at,
                }
            )
        )

        if profile.role is domain.GamificationRole.STUDENT:
            await session.execute(
                sa.update(GamificationStudentProfileModel)
                .where(GamificationStudentProfileModel.user_id == profile.user_id)
                .values(
                    {
                        GamificationStudentProfileModel.streak_days: profile.streak_days,
                        GamificationStudentProfileModel.longest_streak_days: profile.longest_streak_days,
                        GamificationStudentProfileModel.frozen_days: profile.frozen_days,
                        GamificationStudentProfileModel.total_study_seconds: profile.total_study_seconds,
                        GamificationStudentProfileModel.last_finalized_date: profile.last_finalized_date,
                        GamificationStudentProfileModel.last_reconciled_date: profile.last_reconciled_date,
                    }
                )
            )
        elif profile.role is domain.GamificationRole.COUNSELOR:
            await session.execute(
                sa.update(GamificationCounselorProfileModel)
                .where(GamificationCounselorProfileModel.user_id == profile.user_id)
                .values(
                    {
                        GamificationCounselorProfileModel.current_student_count: profile.current_student_count,
                        GamificationCounselorProfileModel.peak_student_count: profile.peak_student_count,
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

    async def add_receipt(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        handler_name: str,
        processed_at: datetime,
    ) -> bool:
        """
        INSERT INTO gamification_event_receipts (event_id, handler_name, processed_at)
        VALUES (:event_id, :handler_name, :processed_at)
        ON CONFLICT DO NOTHING
        RETURNING gamification_event_receipts.event_id;
        """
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
        """
        INSERT INTO gamification_activated_referrals (invitee_user_id, inviter_user_id, source_event_id, activated_at)
        VALUES (:invitee_user_id, :inviter_user_id, :source_event_id, :activated_at)
        ON CONFLICT DO NOTHING
        RETURNING gamification_activated_referrals.invitee_user_id;
        """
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
        """
        INSERT INTO gamification_counselor_students (counselor_id, student_id, source_event_id, is_active, assigned_at, disconnected_at)
        VALUES (:counselor_id, :student_id, :source_event_id, TRUE, :assigned_at, NULL)
        ON CONFLICT (counselor_id, student_id) DO UPDATE SET
            is_active = TRUE,
            disconnected_at = NULL,
            source_event_id = :source_event_id
        WHERE gamification_counselor_students.is_active IS FALSE
        RETURNING gamification_counselor_students.counselor_id;
        """
        statement = (
            pg_insert(GamificationCounselorStudentModel)
            .values(
                {
                    GamificationCounselorStudentModel.counselor_id: counselor_id,
                    GamificationCounselorStudentModel.student_id: student_id,
                    GamificationCounselorStudentModel.source_event_id: event_id,
                    GamificationCounselorStudentModel.is_active: True,
                    GamificationCounselorStudentModel.assigned_at: assigned_at,
                    GamificationCounselorStudentModel.disconnected_at: None,
                }
            )
            .on_conflict_do_update(
                index_elements=[
                    GamificationCounselorStudentModel.counselor_id,
                    GamificationCounselorStudentModel.student_id,
                ],
                set_={
                    GamificationCounselorStudentModel.is_active: True,
                    GamificationCounselorStudentModel.disconnected_at: None,
                    GamificationCounselorStudentModel.source_event_id: event_id,
                },
                where=(GamificationCounselorStudentModel.is_active.is_(False)),
            )
            .returning(GamificationCounselorStudentModel.counselor_id)
        )
        result = await session.execute(statement)

        return result.scalar_one_or_none() is not None

    async def disconnect_counselor_student(
        self,
        session: AsyncSession,
        *,
        counselor_id: domain.UserId,
        student_id: domain.UserId,
        disconnected_at: datetime,
    ) -> bool:
        """
        UPDATE gamification_counselor_students
        SET is_active = FALSE,
            disconnected_at = :disconnected_at
        WHERE counselor_id = :counselor_id
          AND student_id = :student_id
          AND is_active IS TRUE
        RETURNING counselor_id;
        """
        statement = (
            sa.update(GamificationCounselorStudentModel)
            .where(
                GamificationCounselorStudentModel.counselor_id == counselor_id,
                GamificationCounselorStudentModel.student_id == student_id,
                GamificationCounselorStudentModel.is_active.is_(True),
            )
            .values(
                {
                    GamificationCounselorStudentModel.is_active: False,
                    GamificationCounselorStudentModel.disconnected_at: disconnected_at,
                }
            )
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
        """
        SELECT * FROM gamification_achievement_definitions
        [WHERE role = :role]
        [AND achievement_code = :code]
        ORDER BY role, achievement_code, level;
        """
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
        reason: domain.XPGrantReason | str,
        source_key: str,
        occurred_at: datetime,
    ) -> bool:
        """
        INSERT INTO gamification_xp_transactions (id, user_id, amount_half_units, reason, source_key, occurred_at)
        VALUES (:id, :user_id, :amount_half_units, :reason, :source_key, :occurred_at)
        ON CONFLICT DO NOTHING
        RETURNING gamification_xp_transactions.id;
        """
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
        """
        INSERT INTO gamification_study_sessions (session_id, user_id, source_event_id, started_at, completed_at)
        VALUES (:session_id, :user_id, :source_event_id, :started_at, :completed_at)
        ON CONFLICT DO NOTHING
        RETURNING gamification_study_sessions.session_id;
        """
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
        """
        INSERT INTO gamification_daily_activities (user_id, activity_date, studied_seconds, updated_at)
        VALUES (:user_id, :activity_date, :seconds, :at)
        ON CONFLICT (user_id, activity_date) DO UPDATE SET
            studied_seconds = gamification_daily_activities.studied_seconds + :seconds,
            updated_at = :at
        RETURNING gamification_daily_activities.studied_seconds;
        """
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
        """
        SELECT studied_seconds
        FROM gamification_daily_activities
        WHERE user_id = :user_id AND activity_date = :activity_date;
        """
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
        """
        INSERT INTO gamification_streak_day_decisions (user_id, activity_date, status, source_code, source_key, qualified_at, resolved_at, finalized_at)
        VALUES (:user_id, :activity_date, 'QUALIFIED_PENDING', :source_code, :source_key, :qualified_at, NULL, NULL)
        ON CONFLICT DO NOTHING
        RETURNING gamification_streak_day_decisions.activity_date;
        """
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
        """
        SELECT * FROM gamification_streak_day_decisions
        WHERE user_id = :user_id AND activity_date = :activity_date;
        """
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

    async def get_streak_day_decisions_in_range(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        from_date: date,
        to_date: date,
    ) -> dict[date, domain.StreakDayStatus]:
        """
        SELECT activity_date, status
        FROM gamification_streak_day_decisions
        WHERE user_id = :user_id AND activity_date >= :from_date AND activity_date <= :to_date;
        """
        statement = sa.select(
            GamificationStreakDayDecisionModel.activity_date,
            GamificationStreakDayDecisionModel.status,
        ).where(
            GamificationStreakDayDecisionModel.user_id == user_id,
            GamificationStreakDayDecisionModel.activity_date >= from_date,
            GamificationStreakDayDecisionModel.activity_date <= to_date,
        )
        rows = (await session.execute(statement)).tuples().all()
        decisions: dict[date, domain.StreakDayStatus] = {
            activity_date: status for activity_date, status in rows
        }
        return decisions

    async def resolve_streak_day(
        self,
        session: AsyncSession,
        *,
        user_id: domain.UserId,
        activity_date: date,
        status: domain.StreakDayStatus,
        resolved_at: datetime,
    ) -> None:
        """
        INSERT INTO gamification_streak_day_decisions (user_id, activity_date, status, source_code, source_key, qualified_at, resolved_at, finalized_at)
        VALUES (:user_id, :activity_date, :status, NULL, NULL, NULL, :resolved_at, NULL)
        ON CONFLICT (user_id, activity_date) DO UPDATE SET
            status = :status,
            resolved_at = :resolved_at;
        """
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
        """
        UPDATE gamification_streak_day_decisions
        SET finalized_at = :finalized_at
        WHERE user_id = :user_id AND activity_date = :activity_date;
        """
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
        """
        SELECT user_id
        FROM gamification_student_profiles
        WHERE last_finalized_date < :before
        ORDER BY last_finalized_date, user_id
        LIMIT :limit;
        """
        values = await session.scalars(
            sa.select(GamificationStudentProfileModel.user_id)
            .where(
                GamificationStudentProfileModel.last_finalized_date < before,
            )
            .order_by(
                GamificationStudentProfileModel.last_finalized_date,
                GamificationStudentProfileModel.user_id,
            )
            .limit(limit)
        )
        return tuple(domain.UserId(item) for item in values)

    async def _to_domain(
        self,
        session: AsyncSession,
        model: GamificationProfileModel,
        student_model: GamificationStudentProfileModel | None,
        counselor_model: GamificationCounselorProfileModel | None,
    ) -> domain.UserGamification:
        """
        SELECT * FROM gamification_achievements WHERE user_id = :user_id;
        """
        achievement_rows = (
            await session.scalars(
                sa.select(GamificationAchievementModel).where(
                    GamificationAchievementModel.user_id == model.user_id
                )
            )
        ).all()

        achievements = tuple(
            domain.EarnedAchievement(
                code=row.achievement_code,
                level=row.achievement_level,
                earned_at=row.earned_at,
            )
            for row in achievement_rows
        )

        streak_days = student_model.streak_days if student_model else 0
        longest_streak_days = student_model.longest_streak_days if student_model else 0
        frozen_days = student_model.frozen_days if student_model else 0
        total_study_seconds = (
            student_model.total_study_seconds if student_model else 0
        )
        last_finalized_date = (
            student_model.last_finalized_date
            if student_model
            else domain.streak_date(model.created_at) - timedelta(days=1)
        )
        last_reconciled_date = (
            student_model.last_reconciled_date if student_model else last_finalized_date
        )
        current_student_count = (
            counselor_model.current_student_count if counselor_model else 0
        )
        peak_student_count = (
            counselor_model.peak_student_count if counselor_model else 0
        )

        return domain.UserGamification.rehydrate(
            user_id=model.user_id,
            role=model.role,
            total_xp_half_units=model.total_xp_half_units,
            level=model.level,
            streak_days=streak_days,
            longest_streak_days=longest_streak_days,
            activated_invite_count=model.activated_invite_count,
            current_student_count=current_student_count,
            peak_student_count=peak_student_count,
            total_study_seconds=total_study_seconds,
            frozen_days=frozen_days,
            last_finalized_date=last_finalized_date,
            last_reconciled_date=last_reconciled_date,
            created_at=model.created_at,
            updated_at=model.updated_at,
            achievements=achievements,
            # [v2] open_rest=rest,
            # [v2] open_recovery=recovery,
        )
