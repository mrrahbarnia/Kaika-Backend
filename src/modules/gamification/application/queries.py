from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import PostgresGamificationRepository
from .models import (
    AchievementFamilyView,
    AchievementLevelView,
    LevelView,
    ProfileView,
    StreakDayStatusItemView,
    UserAchievementsView,
    UserGamificationProgressView,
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
            progress = await self._repo.get_progress_projection(session, user_id)
            if progress is None:
                raise domain.InvalidGamificationState("Gamification profile was not found")

            achievements_proj = await self._repo.get_achievements_projection(
                session, user_id
            )
            if achievements_proj is None:
                raise domain.InvalidGamificationState("Gamification profile was not found")

            definitions = await self._repo.achievement_definitions(
                session, role=progress.role
            )

        role_levels = domain.get_levels(progress.role)
        next_level_definition = next(
            (item for item in role_levels if item.level > progress.level), None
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

        applicable_codes = (
            (domain.AchievementCode.CONSISTENCY, domain.AchievementCode.REFERRALS)
            if progress.role is domain.GamificationRole.STUDENT
            else (domain.AchievementCode.REFERRALS, domain.AchievementCode.STUDENTS)
        )

        return ProfileView(
            user_id=user_id,
            xp=(progress.total_xp_half_units + 1) // 2,
            level=progress.level,
            next_level=(
                LevelView(
                    level=next_level_definition.level,
                    required_xp=next_level_definition.required_xp,
                )
                if next_level_definition is not None
                else None
            ),
            streak_days=progress.streak_days or 0,
            frozen_days=progress.frozen_days or 0,
            achievements=self._sort_achievement_families(
                tuple(
                    self._achievement_family_view(
                        code=code,
                        progress=(
                            achievements_proj.streak_days
                            if code is domain.AchievementCode.CONSISTENCY
                            else (
                                achievements_proj.peak_student_count
                                if code is domain.AchievementCode.STUDENTS
                                else achievements_proj.activated_invite_count
                            )
                        ),
                        earned_achievements=achievements_proj.earned_achievements,
                        definitions=definitions,
                        achievement_level=achievement_level,
                    )
                    for code in applicable_codes
                )
            ),
        )

    async def get_progress(
        self, *, user_id: domain.UserId, include_role: bool = False
    ) -> UserGamificationProgressView:
        async with self._session_maker() as session:
            projection = await self._repo.get_progress_projection(session, user_id)
            if projection is None:
                raise domain.InvalidGamificationState("Gamification profile was not found")

        role_levels = domain.get_levels(projection.role)
        next_level = next(
            (item for item in role_levels if item.level > projection.level), None
        )
        total_study_minutes = (
            (projection.total_study_seconds // 60)
            if projection.total_study_seconds is not None
            else None
        )
        return UserGamificationProgressView(
            current_level=projection.level,
            current_xp=(projection.total_xp_half_units + 1) // 2,
            next_level=(next_level.level if next_level is not None else None),
            required_xp_for_next_level=(
                next_level.required_xp if next_level is not None else None
            ),
            current_streak_days=projection.streak_days,
            longest_streak_days=projection.longest_streak_days,
            remained_frozen_days=projection.frozen_days,
            current_student_count=projection.current_student_count,
            peak_student_count=projection.peak_student_count,
            role=projection.role if include_role else None,
            total_study_minutes=total_study_minutes,
        )

    async def get_streak_days(
        self,
        *,
        user_id: domain.UserId,
        from_date: date,
        to_date: date,
    ) -> tuple[StreakDayStatusItemView, ...]:
        if from_date > to_date or (to_date - from_date).days + 1 > 31:
            raise domain.InvalidDateRange(
                "date range must not exceed 31 days and from_date must be before or equal to to_date"
            )

        async with self._session_maker() as session:
            role = await self._repo.get_role(session, user_id)
            if role is None:
                raise domain.InvalidGamificationState("Gamification profile was not found")
            if role is not domain.GamificationRole.STUDENT:
                raise domain.CounselorStreakNotAvailable(
                    "streak information is only available for students"
                )

            decisions = await self._repo.get_streak_day_decisions_in_range(
                session,
                user_id=user_id,
                from_date=from_date,
                to_date=to_date,
            )

        now_utc = datetime.now(UTC)
        today = domain.streak_date(now_utc)

        total_days = (to_date - from_date).days + 1
        results: list[StreakDayStatusItemView] = []
        for i in range(total_days):
            day = from_date + timedelta(days=i)
            if day > today:
                status = domain.StreakDateStatus.FUTURE
            elif day == today:
                decision_status = decisions.get(day)
                if decision_status in (
                    domain.StreakDayStatus.ADVANCED,
                    domain.StreakDayStatus.QUALIFIED_PENDING,
                ):
                    status = domain.StreakDateStatus.COMPLETED
                else:
                    status = domain.StreakDateStatus.IN_PROGRESS
            else:
                decision_status = decisions.get(day)
                if decision_status in (
                    domain.StreakDayStatus.ADVANCED,
                    domain.StreakDayStatus.QUALIFIED_PENDING,
                ):
                    status = domain.StreakDateStatus.COMPLETED
                elif decision_status is domain.StreakDayStatus.FROZEN:
                    status = domain.StreakDateStatus.FROZEN
                else:
                    status = domain.StreakDateStatus.UNCOMPLETED

            results.append(StreakDayStatusItemView(date=day, status=status))

        return tuple(results)

    async def get_achievements(
        self, *, user_id: domain.UserId, include_role: bool = False
    ) -> UserAchievementsView:
        async with self._session_maker() as session:
            projection = await self._repo.get_achievements_projection(session, user_id)
            if projection is None:
                raise domain.InvalidGamificationState("Gamification profile was not found")

            definitions = await self._repo.achievement_definitions(
                session, role=projection.role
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

        applicable_codes = (
            (domain.AchievementCode.CONSISTENCY, domain.AchievementCode.REFERRALS)
            if projection.role is domain.GamificationRole.STUDENT
            else (domain.AchievementCode.REFERRALS, domain.AchievementCode.STUDENTS)
        )

        achievements = self._sort_achievement_families(
            tuple(
                self._achievement_family_view(
                    code=code,
                    progress=(
                        projection.streak_days
                        if code is domain.AchievementCode.CONSISTENCY
                        else (
                            projection.peak_student_count
                            if code is domain.AchievementCode.STUDENTS
                            else projection.activated_invite_count
                        )
                    ),
                    earned_achievements=projection.earned_achievements,
                    definitions=definitions,
                    achievement_level=achievement_level,
                )
                for code in applicable_codes
            )
        )
        return UserAchievementsView(
            achievements=achievements,
            role=projection.role if include_role else None,
        )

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

    @staticmethod
    def _sort_achievement_families(
        families: tuple[AchievementFamilyView, ...],
    ) -> tuple[AchievementFamilyView, ...]:
        return tuple(sorted(families, key=lambda item: item.current is None))

    @staticmethod
    def _achievement_family_view(
        *,
        code: domain.AchievementCode,
        progress: int,
        earned_achievements: frozenset[tuple[domain.AchievementCode, int]],
        definitions: tuple[domain.AchievementDefinition, ...],
        achievement_level: Callable[
            [domain.AchievementDefinition | None], AchievementLevelView | None
        ],
    ) -> AchievementFamilyView:
        family_definitions = tuple(item for item in definitions if item.code is code)
        earned_levels = {
            level
            for (earned_code, level) in earned_achievements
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

        return AchievementFamilyView(
            code=code,
            progress=progress,
            current=achievement_level(current_definition),
            next=achievement_level(next_definition),
        )
