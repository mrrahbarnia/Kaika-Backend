from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.const import DBLock

from .. import domain
from ..infra import PostgresGamificationRepository
from .models import (
    AchievementFamilyView,
    AchievementLevelView,
    LevelView,
    ProfileView,
    # [v2] RecoveryView,
    # [v2] RestView,
    XPProgressView,
)


class GamificationQueryService:
    def __init__(
        self,
        *,
        repo: PostgresGamificationRepository,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker

    async def get_profile(self, *, user_id: domain.UserId) -> ProfileView:
        async with self._session_maker() as session:
            profile = await self._required_profile(session, user_id)
            definitions = await self._repo.achievement_definitions(
                session, role=profile.role
            )

        return self._profile_view(profile, definitions)

    async def get_xp_progress(self, *, user_id: domain.UserId) -> XPProgressView:
        async with self._session_maker() as session:
            progress = await self._repo.get_xp_progress(session, user_id)

        if progress is None:
            raise domain.InvalidGamificationState("Gamification profile was not found")

        total_xp_half_units, level, role = progress
        role_levels = domain.get_levels(role)
        next_level = next((item for item in role_levels if item.level > level), None)
        return XPProgressView(
            current_xp=(total_xp_half_units + 1) // 2,
            current_level=level,
            next_level=(next_level.level if next_level is not None else None),
            required_xp_for_next_level=(
                next_level.required_xp if next_level is not None else None
            ),
        )

    async def _required_profile(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> domain.UserGamification:
        profile = await self._repo.get_profile_by_id(
            session, user_id, db_lock=DBLock(is_active=False)
        )
        if profile is None:
            raise domain.InvalidGamificationState("Gamification profile was not found")

        return profile

    @staticmethod
    def _profile_view(
        profile: domain.UserGamification,
        definitions: tuple[domain.AchievementDefinition, ...],
    ) -> ProfileView:
        role_levels = domain.get_levels(profile.role)
        next_level_definition = next(
            (item for item in role_levels if item.level > profile.level), None
        )

        def achievement_level(
            item: domain.AchievementDefinition | None,
        ) -> AchievementLevelView | None:
            if item is None:
                return None

            return AchievementLevelView(
                level=item.level,
                required_progress=item.required_progress,
                reward_xp=item.reward_xp,
                reward_frozen_days=item.reward_frozen_days,
            )

        # [v2] Rest & Recovery for streak - disabled for MVP
        # rest = profile.open_rest
        # recovery = profile.open_recovery

        applicable_codes = (
            (domain.AchievementCode.CONSISTENCY, domain.AchievementCode.REFERRALS)
            if profile.role is domain.GamificationRole.STUDENT
            else (domain.AchievementCode.REFERRALS, domain.AchievementCode.STUDENTS)
        )

        return ProfileView(
            user_id=profile.user_id,
            xp=profile.public_xp,
            level=profile.level,
            next_level=(
                LevelView(
                    level=next_level_definition.level,
                    required_xp=next_level_definition.required_xp,
                )
                if next_level_definition is not None
                else None
            ),
            streak_days=(
                profile.streak_days
                if profile.role is domain.GamificationRole.STUDENT
                else 0
            ),
            frozen_days=(
                profile.frozen_days
                if profile.role is domain.GamificationRole.STUDENT
                else 0
            ),
            # [v2] Rest & Recovery for streak - disabled for MVP
            # rest=(
            #     RestView(
            #         rest_id=rest.rest_id,
            #         start_date=rest.start_date,
            #         end_date=rest.end_date,
            #         status=rest.status,
            #     )
            #     if rest is not None and rest.status is not domain.RestStatus.COMPLETED
            #     else None
            # ),
            # recovery=(
            #     RecoveryView(
            #         challenge_id=recovery.challenge_id,
            #         code=recovery.code,
            #         status=recovery.status,
            #         recoverable_streak=recovery.recoverable_streak,
            #         progress=recovery.progress,
            #         required_sessions=3,
            #         acceptance_deadline=recovery.acceptance_deadline,
            #         completion_deadline=recovery.completion_deadline,
            #     )
            #     if recovery is not None
            #     and recovery.status
            #     in (domain.RecoveryStatus.OFFERED, domain.RecoveryStatus.ACTIVE)
            #     else None
            # ),
            achievements=tuple(
                GamificationQueryService._achievement_family_view(
                    profile=profile,
                    code=code,
                    definitions=definitions,
                    achievement_level=achievement_level,
                )
                for code in applicable_codes
            ),
        )

    @staticmethod
    def _achievement_family_view(
        *,
        profile: domain.UserGamification,
        code: domain.AchievementCode,
        definitions: tuple[domain.AchievementDefinition, ...],
        achievement_level: Callable[
            [domain.AchievementDefinition | None], AchievementLevelView | None
        ],
    ) -> AchievementFamilyView:
        family_definitions = tuple(item for item in definitions if item.code is code)
        earned_levels = {
            level
            for (earned_code, level) in profile.earned_achievements
            if earned_code is code
        }
        current_definition = next(
            (
                item
                for item in reversed(family_definitions)
                if item.level in earned_levels
            ),
            None,
        )
        next_definition = next(
            (
                item
                for item in family_definitions
                if (item.enabled) and (item.level not in earned_levels)
            ),
            None,
        )
        if code is domain.AchievementCode.CONSISTENCY:
            progress = profile.streak_days
        elif code is domain.AchievementCode.STUDENTS:
            progress = profile.assigned_student_count
        else:
            progress = profile.activated_invite_count

        return AchievementFamilyView(
            code=code,
            progress=progress,
            current=achievement_level(current_definition),
            next=achievement_level(next_definition),
        )

