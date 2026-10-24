from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.shared.const import DBLock

from .. import domain
from ..infra import PostgresGamificationRepository
from .models import ProfileView
from .queries import GamificationQueryService


def utc_now() -> datetime:
    return datetime.now(UTC)


_STUDY_STREAK_SOURCE = domain.ActivitySourceCode("study_session")
_EXAM_ANALYSIS_STREAK_SOURCE = domain.ActivitySourceCode("exam_analysis")


class GamificationBootstrapService:
    def __init__(
        self,
        *,
        repo: PostgresGamificationRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def seed_required_data(self) -> int:
        async with self._session_maker.begin() as session:
            return await self._repo.add_missing_achievement_definitions(
                session, domain.INITIAL_ACHIEVEMENT_DEFINITIONS
            )


class GamificationService:
    def __init__(
        self,
        *,
        repo: PostgresGamificationRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        max_frozen_days: int,
        daily_study_minutes: int,
        xp_half_units_per_minute: int,
        max_xp_session_minutes: int,
        exam_analysis_xp: int = 50,
        # [v2] Rest & Recovery for streak - disabled for MVP
        # rest_max_days: int,
        # rest_lead_hours: int,
        # rest_cooldown_days: int,
        finalization_grace_minutes: int,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._max_frozen_days = max_frozen_days
        self._daily_study_seconds = daily_study_minutes * 60
        self._xp_half_units_per_minute = xp_half_units_per_minute
        self._max_xp_session_minutes = max_xp_session_minutes
        self._exam_analysis_xp_half_units = exam_analysis_xp * 2
        # [v2] Rest & Recovery for streak - disabled for MVP
        # self._rest_max_days = rest_max_days
        # self._rest_lead_hours = rest_lead_hours
        # self._rest_cooldown_days = rest_cooldown_days
        self._finalization_grace_minutes = finalization_grace_minutes

    async def get_profile(self, *, user_id: domain.UserId) -> ProfileView:
        query_service = GamificationQueryService(
            repo=self._repo, session_maker=self._session_maker
        )
        return await query_service.get_profile(user_id=user_id)

    async def ensure_profile(
        self,
        *,
        user_id: domain.UserId,
        role: domain.GamificationRole = domain.GamificationRole.STUDENT,
        at: datetime | None = None,
    ) -> None:
        now = at or utc_now()
        async with self._session_maker.begin() as session:
            await self._repo.ensure_profile(
                session,
                user_id=user_id,
                role=role,
                max_frozen_days=self._max_frozen_days,
                at=now,
            )

    async def process_user_activated(
        self,
        *,
        event_id: UUID,
        user_id: domain.UserId,
        role: domain.GamificationRole = domain.GamificationRole.STUDENT,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name="create_profile_on_user_activated",
                processed_at=utc_now(),
            ):
                return

            await self._repo.ensure_profile(
                session,
                user_id=user_id,
                role=role,
                max_frozen_days=self._max_frozen_days,
                at=occurred_at,
            )

    async def process_invited_user_activated(
        self,
        *,
        event_id: UUID,
        inviter_user_id: domain.UserId,
        invitee_user_id: domain.UserId,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name="process_invited_user_activated",
                processed_at=utc_now(),
            ):
                return

            if not await self._repo.add_activated_referral(
                session,
                event_id=event_id,
                inviter_user_id=inviter_user_id,
                invitee_user_id=invitee_user_id,
                activated_at=occurred_at,
            ):
                return

            profile = await self._required_profile(session, inviter_user_id)
            profile.record_activated_invite(at=occurred_at)

            definitions = await self._repo.achievement_definitions(
                session,
                role=profile.role,
                code=domain.AchievementCode.REFERRALS,
            )

            newly_earned = profile.evaluate_achievements(
                code=domain.AchievementCode.REFERRALS,
                progress=profile.activated_invite_count,
                definitions=definitions,
                at=occurred_at,
            )
            await self._apply_achievement_rewards(
                session,
                profile=profile,
                definitions=newly_earned,
                at=occurred_at,
            )
            await self._save_with_events(session, profile)

    async def process_student_invitation_accepted(
        self,
        *,
        event_id: UUID,
        counselor_id: domain.UserId,
        student_id: domain.UserId,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name="process_student_invitation_accepted",
                processed_at=utc_now(),
            ):
                return

            await self._repo.ensure_profile(
                session,
                user_id=counselor_id,
                role=domain.GamificationRole.COUNSELOR,
                max_frozen_days=self._max_frozen_days,
                at=occurred_at,
            )

            if not await self._repo.add_counselor_student(
                session,
                event_id=event_id,
                counselor_id=counselor_id,
                student_id=student_id,
                assigned_at=occurred_at,
            ):
                return

            profile = await self._required_profile(session, counselor_id)
            profile.record_assigned_student(at=occurred_at)

            definitions = await self._repo.achievement_definitions(
                session,
                role=domain.GamificationRole.COUNSELOR,
                code=domain.AchievementCode.STUDENTS,
            )

            newly_earned = profile.evaluate_achievements(
                code=domain.AchievementCode.STUDENTS,
                progress=profile.peak_student_count,
                definitions=definitions,
                at=occurred_at,
            )
            await self._apply_achievement_rewards(
                session,
                profile=profile,
                definitions=newly_earned,
                at=occurred_at,
            )
            await self._save_with_events(session, profile)

    async def process_counselor_relation_disconnected(
        self,
        *,
        event_id: UUID,
        counselor_id: domain.UserId,
        student_id: domain.UserId,
        occurred_at: datetime,
    ) -> None:
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name="process_counselor_relation_disconnected",
                processed_at=utc_now(),
            ):
                return

            if not await self._repo.disconnect_counselor_student(
                session,
                counselor_id=counselor_id,
                student_id=student_id,
                disconnected_at=occurred_at,
            ):
                return

            profile = await self._required_profile(session, counselor_id)
            profile.record_disconnected_student(at=occurred_at)
            await self._save_with_events(session, profile)

    async def process_study_session(
        self,
        *,
        event_id: UUID,
        session_id: domain.SessionId,
        user_id: domain.UserId,
        started_at: datetime | None,
        completed_at: datetime,
    ) -> None:
        processed_at = utc_now()
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name="process_study_session_completed",
                processed_at=processed_at,
            ):
                return

            if started_at is None:
                return

            allocations = domain.split_session_seconds(
                started_at=started_at, completed_at=completed_at
            )

            await self._repo.ensure_profile(
                session,
                user_id=user_id,
                max_frozen_days=self._max_frozen_days,
                at=completed_at,
            )

            profile = await self._required_profile(session, user_id)
            if profile.role is domain.GamificationRole.COUNSELOR:
                return

            if not await self._repo.add_study_session(
                session,
                event_id=event_id,
                session_id=session_id,
                user_id=user_id,
                started_at=started_at,
                completed_at=completed_at,
            ):
                return

            event_through = self._finalization_through(completed_at)
            if profile.last_finalized_date < event_through:
                await self._finalize_through(
                    session,
                    profile=profile,
                    through=event_through,
                    now=processed_at,
                )

            duration_seconds = int((completed_at - started_at).total_seconds())
            profile.record_study_session(
                duration_seconds=duration_seconds,
                at=completed_at,
            )
            amount_half_units = domain.calculate_study_xp_half_units(
                duration_seconds=duration_seconds,
                half_units_per_minute=self._xp_half_units_per_minute,
                maximum_minutes=self._max_xp_session_minutes,
            )
            if amount_half_units > 0:
                transaction_id = domain.XPTransactionId(uuid7())
                inserted = await self._repo.add_xp_transaction(
                    session,
                    transaction_id=transaction_id,
                    user_id=user_id,
                    amount_half_units=amount_half_units,
                    reason=domain.XPGrantReason.STUDY_SESSION_COMPLETED,
                    source_key=f"study-session:{session_id}",
                    occurred_at=completed_at,
                )
                if inserted:
                    profile.grant_xp(
                        transaction_id=transaction_id,
                        amount_half_units=amount_half_units,
                        reason=domain.XPGrantReason.STUDY_SESSION_COMPLETED,
                        at=completed_at,
                    )

            for activity_date, seconds in allocations.items():
                if activity_date > profile.last_finalized_date:
                    studied_seconds = await self._repo.add_daily_seconds(
                        session,
                        user_id=user_id,
                        activity_date=activity_date,
                        seconds=seconds,
                        at=completed_at,
                    )
                    if domain.qualifies_study_streak_date(
                        cumulative_seconds=studied_seconds,
                        required_seconds=self._daily_study_seconds,
                    ):
                        await self._repo.add_streak_qualification(
                            session,
                            user_id=user_id,
                            activity_date=activity_date,
                            source_code=_STUDY_STREAK_SOURCE,
                            source_key=f"study-session:{session_id}",
                            qualified_at=completed_at,
                        )

            # [v2] Rest & Recovery for streak - disabled for MVP
            # recovery = profile.open_recovery
            # if (
            #     (recovery is not None)
            #     and (recovery.status is domain.RecoveryStatus.ACTIVE)
            #     and (domain.streak_date(completed_at) > profile.last_finalized_date)
            #     and (recovery.accepted_at is not None)
            #     and (recovery.completion_deadline is not None)
            #     and (
            #         recovery.accepted_at <= completed_at <= recovery.completion_deadline
            #     )
            #     and domain.qualifies_study_recovery_session(
            #         duration_seconds=duration_seconds
            #     )
            #     and await self._repo.add_recovery_session(
            #         session,
            #         challenge_id=recovery.challenge_id,
            #         session_id=session_id,
            #         completed_at=completed_at,
            #         duration_seconds=duration_seconds,
            #     )
            # ):
            #     profile.set_recovery_progress(
            #         progress=recovery.progress + 1, at=completed_at
            #     )
            await self._reconcile_pending_qualifications(
                session, profile=profile, at=processed_at
            )
            await self._save_with_events(session, profile)

    async def process_exam_analysis_completed(
        self,
        *,
        event_id: UUID,
        exam_analysis_id: UUID,
        student_id: domain.UserId,
        occurred_at: datetime,
    ) -> None:
        processed_at = utc_now()
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name="process_exam_analysis_completed",
                processed_at=processed_at,
            ):
                return

            await self._repo.ensure_profile(
                session,
                user_id=student_id,
                max_frozen_days=self._max_frozen_days,
                at=occurred_at,
            )

            profile = await self._required_profile(session, student_id)
            if profile.role is not domain.GamificationRole.STUDENT:
                return

            event_through = self._finalization_through(occurred_at)
            if profile.last_finalized_date < event_through:
                await self._finalize_through(
                    session,
                    profile=profile,
                    through=event_through,
                    now=processed_at,
                )

            amount_half_units = self._exam_analysis_xp_half_units
            if amount_half_units > 0:
                transaction_id = domain.XPTransactionId(uuid7())
                inserted = await self._repo.add_xp_transaction(
                    session,
                    transaction_id=transaction_id,
                    user_id=student_id,
                    amount_half_units=amount_half_units,
                    reason=domain.XPGrantReason.EXAM_ANALYSIS_COMPLETED,
                    source_key=f"exam-analysis:{exam_analysis_id}",
                    occurred_at=occurred_at,
                )
                if inserted:
                    profile.grant_xp(
                        transaction_id=transaction_id,
                        amount_half_units=amount_half_units,
                        reason=domain.XPGrantReason.EXAM_ANALYSIS_COMPLETED,
                        at=occurred_at,
                    )

            activity_date = domain.streak_date(occurred_at)
            if activity_date > profile.last_finalized_date:
                await self._repo.add_streak_qualification(
                    session,
                    user_id=student_id,
                    activity_date=activity_date,
                    source_code=_EXAM_ANALYSIS_STREAK_SOURCE,
                    source_key=f"exam-analysis:{exam_analysis_id}",
                    qualified_at=occurred_at,
                )

            await self._reconcile_pending_qualifications(
                session, profile=profile, at=processed_at
            )
            await self._save_with_events(session, profile)

    async def process_streak_qualification(
        self,
        *,
        event_id: UUID,
        user_id: domain.UserId,
        activity_date: date,
        source_code: domain.ActivitySourceCode,
        source_key: str,
        qualified_at: datetime,
    ) -> None:
        """Record a source-qualified date without assuming Study semantics."""
        source_value = str(source_code).strip()
        if not source_value or len(source_value) > 64:
            raise ValueError("source_code must contain between 1 and 64 characters")
        if not source_key or len(source_key) > 255:
            raise ValueError("source_key must contain between 1 and 255 characters")

        processed_at = utc_now()
        async with self._session_maker.begin() as session:
            if not await self._repo.add_receipt(
                session,
                event_id=event_id,
                handler_name=f"process_streak_qualification:{source_value}",
                processed_at=processed_at,
            ):
                return

            await self._repo.ensure_profile(
                session,
                user_id=user_id,
                max_frozen_days=self._max_frozen_days,
                at=qualified_at,
            )
            profile = await self._required_profile(session, user_id)
            if activity_date <= profile.last_finalized_date:
                return

            await self._repo.add_streak_qualification(
                session,
                user_id=user_id,
                activity_date=activity_date,
                source_code=domain.ActivitySourceCode(source_value),
                source_key=source_key,
                qualified_at=qualified_at,
            )
            await self._reconcile_pending_qualifications(
                session, profile=profile, at=processed_at
            )
            await self._save_with_events(session, profile)

    # [v2] Rest & Recovery for streak - disabled for MVP
    # async def schedule_rest(
    #     self, *, user_id: domain.UserId, start_date: date, end_date: date
    # ) -> domain.RestId:
    #     now = utc_now()
    #     rest_id = domain.RestId(uuid7())
    #
    #     async with self._session_maker.begin() as session:
    #         profile = await self._required_profile(session, user_id)
    #         previous_start = await self._repo.previous_rest_start(session, user_id)
    #
    #         profile.schedule_rest(
    #             rest_id=rest_id,
    #             start_date=start_date,
    #             end_date=end_date,
    #             now=now,
    #             max_days=self._rest_max_days,
    #             lead_hours=self._rest_lead_hours,
    #             cooldown_days=self._rest_cooldown_days,
    #             previous_rest_start=previous_start,
    #         )
    #         await self._save_with_events(session, profile)
    #
    #     return rest_id
    #
    # async def accept_recovery(
    #     self, *, user_id: domain.UserId, challenge_id: domain.RecoveryChallengeId
    # ) -> None:
    #     now = utc_now()
    #     async with self._session_maker.begin() as session:
    #         profile = await self._required_profile(session, user_id)
    #         profile.accept_recovery(challenge_id=challenge_id, at=now)
    #         await self._save_with_events(session, profile)

    async def run_maintenance(
        self, *, at: datetime | None = None, batch_size: int = 100
    ) -> int:
        now = at or utc_now()
        through = self._finalization_through(now)
        processed = 0
        while True:
            async with self._session_maker() as read_session:
                user_ids = await self._repo.due_user_ids(
                    read_session, before=through, limit=batch_size
                )
            if not user_ids:
                break
            for user_id in user_ids:
                async with self._session_maker.begin() as session:
                    profile = await self._required_profile(session, user_id)
                    if profile.last_finalized_date >= through:
                        continue
                    await self._finalize_through(
                        session, profile=profile, through=through, now=now
                    )
                    await self._save_with_events(session, profile)
                    processed += 1
        return processed

    def _finalization_through(self, at: datetime) -> date:
        today = domain.streak_date(at)
        grace_boundary = domain.streak_day_start_utc(today) + timedelta(
            minutes=self._finalization_grace_minutes,
        )
        return today - timedelta(days=1 if at >= grace_boundary else 2)

    async def _finalize_through(
        self,
        session: AsyncSession,
        *,
        profile: domain.UserGamification,
        through: date,
        now: datetime,
    ) -> None:
        if profile.role is domain.GamificationRole.COUNSELOR:
            profile.last_finalized_date = max(profile.last_finalized_date, through)
            profile.last_reconciled_date = max(profile.last_reconciled_date, through)
            return

        day = profile.last_finalized_date + timedelta(days=1)

        while day <= through:
            decision_at = domain.streak_day_start_utc(day + timedelta(days=1))
            decision_at += timedelta(minutes=self._finalization_grace_minutes)
            # [v2] Rest & Recovery for streak - disabled for MVP
            # if profile.expire_recovery(at=decision_at):
            #     # Persist the terminal row before removing it from the aggregate's
            #     # open slot, allowing a later break in the same catch-up run to
            #     # create a new recovery offer.
            #     await self._repo.update_profile(session, profile)
            #     profile.discard_terminal_recovery()
            if day > profile.last_reconciled_date:
                decision = await self._repo.get_streak_day_decision(
                    session, user_id=profile.user_id, activity_date=day
                )
                await self._resolve_streak_day(
                    session,
                    profile=profile,
                    day=day,
                    qualified=(
                        decision is not None
                        and decision.status is domain.StreakDayStatus.QUALIFIED_PENDING
                    ),
                    at=decision_at,
                )
            await self._repo.finalize_streak_day(
                session,
                user_id=profile.user_id,
                activity_date=day,
                finalized_at=decision_at,
            )
            profile.finalize_streak_day(day=day, at=decision_at)
            next_day = day + timedelta(days=1)
            if next_day.day == 1:
                profile.refill_frozen_days(
                    maximum=self._max_frozen_days, at=decision_at
                )
            # [v2] Rest & Recovery for streak - disabled for MVP
            # profile.refresh_rest_status(day=next_day, at=decision_at)
            day = next_day
        await self._reconcile_pending_qualifications(session, profile=profile, at=now)

    async def _reconcile_pending_qualifications(
        self,
        session: AsyncSession,
        *,
        profile: domain.UserGamification,
        at: datetime,
    ) -> None:
        if profile.role is domain.GamificationRole.COUNSELOR:
            return

        while True:
            day = profile.last_reconciled_date + timedelta(days=1)

            decision = await self._repo.get_streak_day_decision(
                session, user_id=profile.user_id, activity_date=day
            )
            if (
                decision is None
                or decision.status is not domain.StreakDayStatus.QUALIFIED_PENDING
            ):
                return

            await self._resolve_streak_day(
                session,
                profile=profile,
                day=day,
                qualified=True,
                at=at,
            )

    async def _resolve_streak_day(
        self,
        session: AsyncSession,
        *,
        profile: domain.UserGamification,
        day: date,
        qualified: bool,
        at: datetime,
    ) -> None:
        # [v2] Rest & Recovery for streak - disabled for MVP
        # is_paused = await self._repo.rest_covers(
        #     session, user_id=profile.user_id, day=day
        # ) or self._profile_recovery_covers(profile=profile, day=day)
        # if not is_paused:
        #     is_paused = await self._repo.recovery_covers(
        #         session, user_id=profile.user_id, day=day
        #     )
        is_paused = False
        status = profile.reconcile_streak_day(
            day=day,
            qualified=qualified,
            paused=is_paused,
            # [v2] challenge_id=domain.RecoveryChallengeId(uuid7()),
            at=at,
        )
        await self._repo.resolve_streak_day(
            session,
            user_id=profile.user_id,
            activity_date=day,
            status=status,
            resolved_at=at,
        )
        if status is not domain.StreakDayStatus.ADVANCED:
            return

        consistency_definitions = await self._repo.achievement_definitions(
            session, code=domain.AchievementCode.CONSISTENCY
        )
        newly_earned = profile.evaluate_achievements(
            code=domain.AchievementCode.CONSISTENCY,
            progress=profile.streak_days,
            definitions=consistency_definitions,
            at=at,
        )
        await self._apply_achievement_rewards(
            session, profile=profile, definitions=newly_earned, at=at
        )

    # [v2] Rest & Recovery for streak - disabled for MVP
    # @staticmethod
    # def _profile_recovery_covers(
    #     *, profile: domain.UserGamification, day: date
    # ) -> bool:
    #     recovery = profile.open_recovery
    #     if recovery is None:
    #         return False
    #     day_start = domain.streak_day_start_utc(day)
    #     day_end = domain.streak_day_start_utc(day + timedelta(days=1))
    #     end = (
    #         recovery.completed_at
    #         or recovery.completion_deadline
    #         or recovery.acceptance_deadline
    #     )
    #     return recovery.offered_at < day_end and end >= day_start

    async def _apply_achievement_rewards(
        self,
        session: AsyncSession,
        *,
        profile: domain.UserGamification,
        definitions: tuple[domain.AchievementDefinition, ...],
        at: datetime,
    ) -> None:
        for definition in definitions:
            if definition.reward_xp:
                transaction_id = domain.XPTransactionId(uuid7())
                source_key = f"achievement:{profile.user_id}:{definition.code.value}:{definition.level}"
                if await self._repo.add_xp_transaction(
                    session,
                    transaction_id=transaction_id,
                    user_id=profile.user_id,
                    amount_half_units=definition.reward_xp * 2,
                    reason=domain.XPGrantReason.ACHIEVEMENT_REWARD,
                    source_key=source_key,
                    occurred_at=at,
                ):
                    profile.grant_xp(
                        transaction_id=transaction_id,
                        amount_half_units=definition.reward_xp * 2,
                        reason=domain.XPGrantReason.ACHIEVEMENT_REWARD,
                        at=at,
                    )

            if definition.reward_frozen_days:
                profile.add_frozen_reward(
                    amount=definition.reward_frozen_days,
                    maximum=self._max_frozen_days,
                    at=at,
                )

    async def _required_profile(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> domain.UserGamification:
        profile = await self._repo.get_profile_by_id(
            session, user_id, db_lock=DBLock(is_active=True)
        )
        if profile is None:
            raise domain.InvalidGamificationState("Gamification profile was not found")

        return profile

    async def _save_with_events(
        self, session: AsyncSession, profile: domain.UserGamification
    ) -> None:
        await self._repo.update_profile(session, profile)
        await self._outbox_writer.write(
            session=session, events=profile.collect_events(), schema_version=1
        )
