# from dataclasses import replace
from datetime import date, datetime, timedelta

from src.shared.const import AggregateRoot

from . import errors, events
from .catalog import (
    AchievementCode,
    AchievementDefinition,
    get_levels,
    # RecoveryChallengeCode,
)
from .models import (
    EarnedAchievement,
    # PlannedRest,
    # RecoveryChallenge,
    # RecoveryStatus,
    # RestStatus,
    StreakDayStatus,
)
from .policies import streak_date  # [v2] streak_day_start_utc
from .types import (
    GamificationRole,
    UserId,
    XPGrantReason,
    XPTransactionId,  # RecoveryChallengeId, RestId
)


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ValueError("Gamification timestamps must be timezone-aware UTC")


class UserGamification(AggregateRoot):
    def __init__(
        self,
        *,
        user_id: UserId,
        role: GamificationRole = GamificationRole.STUDENT,
        max_frozen_days: int,
        created_at: datetime,
    ) -> None:
        super().__init__()

        _validate_utc(created_at)

        if max_frozen_days < 0:
            raise errors.InvalidGamificationState("negative frozen-day capacity")

        self.user_id = user_id
        self.role = role
        self.total_xp_half_units = 0
        self.level = 1
        self.streak_days = 0
        self.longest_streak_days = 0
        self.activated_invite_count = 0
        self.current_student_count = 0
        self.peak_student_count = 0
        self.total_study_seconds = 0
        self.frozen_days = max_frozen_days if role is GamificationRole.STUDENT else 0
        self.last_finalized_date = streak_date(created_at) - timedelta(days=1)
        self.last_reconciled_date = self.last_finalized_date
        self.created_at = created_at
        self.updated_at = created_at
        self.earned_achievements: dict[tuple[AchievementCode, int], datetime] = {}

        # [v2] Rest & Recovery for streak - disabled for MVP
        # self.open_rest: PlannedRest | None = None
        # self.open_recovery: RecoveryChallenge | None = None

    @classmethod
    def rehydrate(
        cls,
        *,
        user_id: UserId,
        role: GamificationRole = GamificationRole.STUDENT,
        total_xp_half_units: int,
        level: int,
        streak_days: int,
        longest_streak_days: int = 0,
        activated_invite_count: int,
        current_student_count: int = 0,
        peak_student_count: int = 0,
        total_study_seconds: int = 0,
        frozen_days: int,
        last_finalized_date: date,
        last_reconciled_date: date,
        created_at: datetime,
        updated_at: datetime,
        achievements: tuple[EarnedAchievement, ...] = (),
        # [v2] Rest & Recovery for streak - disabled for MVP
        # open_rest: PlannedRest | None = None,
        # open_recovery: RecoveryChallenge | None = None,
    ) -> "UserGamification":
        _validate_utc(created_at)
        _validate_utc(updated_at)

        if (
            min(
                total_xp_half_units,
                streak_days,
                longest_streak_days,
                activated_invite_count,
                current_student_count,
                peak_student_count,
                total_study_seconds,
                frozen_days,
            )
            < 0
            or longest_streak_days < streak_days
            or peak_student_count < current_student_count
            or level < 1
            or last_reconciled_date < last_finalized_date
        ):
            raise errors.InvalidGamificationState("invalid profile counters")

        instance = cls.__new__(cls)
        AggregateRoot.__init__(instance)
        instance.user_id = user_id
        instance.role = role
        instance.total_xp_half_units = total_xp_half_units
        instance.level = level
        instance.streak_days = streak_days
        instance.longest_streak_days = longest_streak_days
        instance.activated_invite_count = activated_invite_count
        instance.current_student_count = current_student_count
        instance.peak_student_count = peak_student_count
        instance.total_study_seconds = total_study_seconds
        instance.frozen_days = frozen_days
        instance.last_finalized_date = last_finalized_date
        instance.last_reconciled_date = last_reconciled_date
        instance.created_at = created_at
        instance.updated_at = updated_at
        instance.earned_achievements = {
            (item.code, item.level): item.earned_at for item in achievements
        }
        # [v2] Rest & Recovery for streak - disabled for MVP
        # instance.open_rest = open_rest
        # instance.open_recovery = open_recovery
        return instance

    @property
    def public_xp(self) -> int:
        return (self.total_xp_half_units + 1) // 2

    def grant_xp(
        self,
        *,
        transaction_id: XPTransactionId,
        amount_half_units: int,
        reason: XPGrantReason,
        at: datetime,
    ) -> None:
        _validate_utc(at)

        if amount_half_units <= 0:
            return

        self.total_xp_half_units += amount_half_units
        self.updated_at = at
        self._record(
            events.XPGranted(
                transaction_id=transaction_id,
                user_id=self.user_id,
                amount_half_units=amount_half_units,
                reason=reason,
                occurred_at=at,
            )
        )

        for definition in get_levels(self.role):
            if (
                definition.level > self.level
                and self.public_xp >= definition.required_xp
            ):
                previous = self.level
                self.level = definition.level
                self._record(
                    events.UserLeveledUp(
                        user_id=self.user_id,
                        previous_level=previous,
                        new_level=self.level,
                        occurred_at=at,
                    )
                )

    def reconcile_streak_day(
        self,
        *,
        day: date,
        qualified: bool,
        paused: bool = False,
        challenge_id: object = None,  # [v2] RecoveryChallengeId | None = None
        at: datetime,
    ) -> StreakDayStatus:
        _validate_utc(at)

        if self.role is not GamificationRole.STUDENT:
            raise errors.RoleActionNotAllowed(
                "streak reconciliation is only available for students"
            )

        expected = self.last_reconciled_date + timedelta(days=1)
        if day != expected:
            raise errors.InvalidGamificationState(
                "streak dates must be reconciled chronologically"
            )

        self.last_reconciled_date = day
        self.updated_at = at
        # [v2] Rest & Recovery for streak - disabled for MVP
        # if paused:
        #     return StreakDayStatus.PAUSED

        if not qualified:
            if self.streak_days == 0:
                return StreakDayStatus.INACTIVE
            if self.consume_frozen_day(day=day, at=at):
                return StreakDayStatus.FROZEN
            # [v2] Rest & Recovery for streak - disabled for MVP
            # if challenge_id is None:
            #     raise errors.InvalidGamificationState(
            #         "a recovery challenge identifier is required for a broken streak"
            #     )
            # self.offer_recovery(challenge_id=challenge_id, at=at)
            self.streak_days = 0
            return StreakDayStatus.BROKEN

        self.streak_days += 1
        self.longest_streak_days = max(self.longest_streak_days, self.streak_days)
        self.updated_at = at
        self._record(
            events.StreakAdvanced(
                user_id=self.user_id,
                day=day,
                streak_days=self.streak_days,
                occurred_at=at,
            )
        )
        return StreakDayStatus.ADVANCED

    def finalize_streak_day(self, *, day: date, at: datetime) -> None:
        _validate_utc(at)
        expected = self.last_finalized_date + timedelta(days=1)
        if day != expected or day > self.last_reconciled_date:
            raise errors.InvalidGamificationState(
                "streak dates must be finalized chronologically after reconciliation"
            )
        self.last_finalized_date = day
        self.updated_at = at

    def advance_streak(self, *, day: date, at: datetime) -> None:
        status = self.reconcile_streak_day(
            day=day,
            qualified=True,
            paused=False,
            challenge_id=None,
            at=at,
        )
        if status is not StreakDayStatus.ADVANCED:
            raise errors.InvalidGamificationState(
                "qualified streak day did not advance"
            )

    def record_activated_invite(self, *, at: datetime) -> None:
        _validate_utc(at)

        self.activated_invite_count += 1
        self.updated_at = at

    def record_study_session(self, *, duration_seconds: int, at: datetime) -> None:
        _validate_utc(at)

        if duration_seconds < 0:
            raise errors.InvalidGamificationState("study duration cannot be negative")

        if self.role is not GamificationRole.STUDENT:
            raise errors.RoleActionNotAllowed("only students track study sessions")

        self.total_study_seconds += duration_seconds
        self.updated_at = at

    def record_assigned_student(self, *, at: datetime) -> None:
        _validate_utc(at)

        if self.role is not GamificationRole.COUNSELOR:
            raise errors.RoleActionNotAllowed("only counselors track assigned students")

        self.current_student_count += 1
        self.peak_student_count = max(
            self.peak_student_count, self.current_student_count
        )
        self.updated_at = at

    def record_disconnected_student(self, *, at: datetime) -> None:
        _validate_utc(at)

        if self.role is not GamificationRole.COUNSELOR:
            raise errors.RoleActionNotAllowed("only counselors track assigned students")

        self.current_student_count = max(0, self.current_student_count - 1)
        self.updated_at = at

    def evaluate_achievements(
        self,
        *,
        code: AchievementCode,
        progress: int,
        definitions: tuple[AchievementDefinition, ...],
        at: datetime,
    ) -> tuple[AchievementDefinition, ...]:
        _validate_utc(at)

        if progress < 0:
            raise errors.InvalidGamificationState("negative achievement progress")

        newly_earned: list[AchievementDefinition] = []
        for definition in definitions:
            if (
                (definition.code is not code)
                or (not definition.enabled)
                or (definition.role is not self.role)
            ):
                continue

            key = (definition.code, definition.level)
            if (key not in self.earned_achievements) and (
                progress >= definition.required_progress
            ):
                self.earned_achievements[key] = at
                newly_earned.append(definition)
                self._record(
                    events.AchievementEarned(
                        user_id=self.user_id,
                        achievement_code=definition.code,
                        achievement_level=definition.level,
                        occurred_at=at,
                    )
                )

        return tuple(newly_earned)

    def consume_frozen_day(self, *, day: date, at: datetime) -> bool:
        _validate_utc(at)

        if self.role is not GamificationRole.STUDENT:
            return False

        if self.frozen_days == 0:
            return False

        self.frozen_days -= 1
        self.updated_at = at
        self._record(
            events.FrozenDayConsumed(
                user_id=self.user_id,
                day=day,
                remaining_frozen_days=self.frozen_days,
                occurred_at=at,
            )
        )
        return True

    def refill_frozen_days(self, *, maximum: int, at: datetime) -> None:
        _validate_utc(at)

        if self.role is not GamificationRole.STUDENT:
            return

        if maximum < 0:
            raise errors.InvalidGamificationState("negative frozen-day capacity")

        if self.frozen_days == maximum:
            return

        self.frozen_days = maximum
        self.updated_at = at
        self._record(
            events.FrozenDaysRefilled(
                user_id=self.user_id,
                frozen_days=maximum,
                occurred_at=at,
            )
        )

    def add_frozen_reward(self, *, amount: int, maximum: int, at: datetime) -> None:
        _validate_utc(at)

        if self.role is not GamificationRole.STUDENT:
            return

        self.frozen_days = min(maximum, self.frozen_days + amount)
        self.updated_at = at

    # [v2] Rest & Recovery for streak - disabled for MVP
    # def schedule_rest(
    #     self,
    #     *,
    #     rest_id: RestId,
    #     start_date: date,
    #     end_date: date,
    #     now: datetime,
    #     max_days: int,
    #     lead_hours: int,
    #     cooldown_days: int,
    #     previous_rest_start: date | None,
    # ) -> PlannedRest:
    #     _validate_utc(now)
    #
    #     duration = (end_date - start_date).days + 1
    #     if (
    #         (self.streak_days <= 0)
    #         or (self.open_recovery is not None)
    #         or (self.open_rest is not None)
    #     ):
    #         raise errors.PlannedRestNotAllowed(
    #             "active streak without open rest or recovery required"
    #         )
    #
    #     if (duration < 1) or (duration > max_days):
    #         raise errors.PlannedRestNotAllowed(
    #             "rest duration is outside the allowed range"
    #         )
    #
    #     if streak_day_start_utc(start_date) < now + timedelta(hours=lead_hours):
    #         raise errors.PlannedRestNotAllowed("rest does not meet the lead time")
    #
    #     if (previous_rest_start is not None) and (
    #         start_date < previous_rest_start + timedelta(days=cooldown_days)
    #     ):
    #         raise errors.PlannedRestNotAllowed("rest cooldown is active")
    #
    #     rest = PlannedRest(
    #         rest_id=rest_id,
    #         start_date=start_date,
    #         end_date=end_date,
    #         status=self._rest_status(
    #             start_date=start_date, end_date=end_date, today=streak_date(now)
    #         ),
    #         created_at=now,
    #     )
    #     self.open_rest = rest
    #     self.updated_at = now
    #     self._record(
    #         events.PlannedRestScheduled(
    #             rest_id=rest_id,
    #             user_id=self.user_id,
    #             start_date=start_date,
    #             end_date=end_date,
    #             occurred_at=now,
    #         )
    #     )
    #     return rest
    #
    # def offer_recovery(
    #     self,
    #     *,
    #     challenge_id: RecoveryChallengeId,
    #     at: datetime,
    # ) -> RecoveryChallenge | None:
    #     _validate_utc(at)
    #
    #     if (self.streak_days <= 0) or (self.open_recovery is not None):
    #         return None
    #
    #     challenge = RecoveryChallenge(
    #         challenge_id=challenge_id,
    #         code=RecoveryChallengeCode.THREE_TWO_HOUR_SESSIONS,
    #         status=RecoveryStatus.OFFERED,
    #         recoverable_streak=self.streak_days,
    #         offered_at=at,
    #         acceptance_deadline=at + timedelta(hours=72),
    #     )
    #     self.streak_days = 0
    #     self.open_recovery = challenge
    #     self.updated_at = at
    #     self._record(
    #         events.StreakRecoveryOffered(
    #             challenge_id=challenge_id,
    #             user_id=self.user_id,
    #             challenge_code=challenge.code,
    #             recoverable_streak=challenge.recoverable_streak,
    #             acceptance_deadline=challenge.acceptance_deadline,
    #             occurred_at=at,
    #         )
    #     )
    #     return challenge
    #
    # def accept_recovery(
    #     self, *, challenge_id: RecoveryChallengeId, at: datetime
    # ) -> RecoveryChallenge:
    #     _validate_utc(at)
    #
    #     recovery = self.open_recovery
    #     if (recovery is None) or (recovery.challenge_id != challenge_id):
    #         raise errors.RecoveryChallengeNotFound(str(challenge_id))
    #
    #     if (recovery.status is not RecoveryStatus.OFFERED) or (
    #         at > recovery.acceptance_deadline
    #     ):
    #         raise errors.RecoveryChallengeNotAllowed("recovery offer is not available")
    #
    #     accepted = RecoveryChallenge(
    #         challenge_id=recovery.challenge_id,
    #         code=recovery.code,
    #         status=RecoveryStatus.ACTIVE,
    #         recoverable_streak=recovery.recoverable_streak,
    #         offered_at=recovery.offered_at,
    #         acceptance_deadline=recovery.acceptance_deadline,
    #         accepted_at=at,
    #         completion_deadline=at + timedelta(days=7),
    #     )
    #     self.open_recovery = accepted
    #     self.updated_at = at
    #     completion_deadline = accepted.completion_deadline
    #     if completion_deadline is None:
    #         raise errors.InvalidGamificationState("accepted recovery has no deadline")
    #     self._record(
    #         events.StreakRecoveryAccepted(
    #             challenge_id=challenge_id,
    #             user_id=self.user_id,
    #             completion_deadline=completion_deadline,
    #             occurred_at=at,
    #         )
    #     )
    #     return accepted
    #
    # def set_recovery_progress(self, *, progress: int, at: datetime) -> None:
    #     recovery = self.open_recovery
    #     if (recovery is None) or (recovery.status is not RecoveryStatus.ACTIVE):
    #         return
    #
    #     if progress < 3:
    #         self.open_recovery = replace(recovery, progress=progress)
    #         return
    #
    #     self.streak_days = recovery.recoverable_streak
    #     self.open_recovery = replace(
    #         recovery,
    #         status=RecoveryStatus.COMPLETED,
    #         completed_at=at,
    #         progress=progress,
    #     )
    #     self.updated_at = at
    #     self._record(
    #         events.StreakRecovered(
    #             challenge_id=recovery.challenge_id,
    #             user_id=self.user_id,
    #             restored_streak=self.streak_days,
    #             occurred_at=at,
    #         )
    #     )
    #
    # def expire_recovery(self, *, at: datetime) -> bool:
    #     recovery = self.open_recovery
    #     if recovery is None:
    #         return False
    #
    #     deadline = (
    #         recovery.acceptance_deadline
    #         if recovery.status is RecoveryStatus.OFFERED
    #         else recovery.completion_deadline
    #     )
    #
    #     if (
    #         (recovery.status not in (RecoveryStatus.OFFERED, RecoveryStatus.ACTIVE))
    #         or (deadline is None)
    #         or (at <= deadline)
    #     ):
    #         return False
    #
    #     self.open_recovery = replace(
    #         recovery, status=RecoveryStatus.EXPIRED, completed_at=at
    #     )
    #     self.updated_at = at
    #     self._record(
    #         events.StreakRecoveryExpired(
    #             challenge_id=recovery.challenge_id,
    #             user_id=self.user_id,
    #             occurred_at=at,
    #         )
    #     )
    #     return True
    #
    # def discard_terminal_recovery(self) -> None:
    #     recovery = self.open_recovery
    #     if recovery is None:
    #         return
    #
    #     if recovery.status not in (
    #         RecoveryStatus.COMPLETED,
    #         RecoveryStatus.EXPIRED,
    #     ):
    #         raise errors.InvalidGamificationState(
    #             "an open recovery cannot be discarded"
    #         )
    #
    #     self.open_recovery = None
    #
    # def refresh_rest_status(self, *, day: date, at: datetime) -> None:
    #     rest = self.open_rest
    #     if rest is None:
    #         return
    #
    #     status = self._rest_status(
    #         start_date=rest.start_date, end_date=rest.end_date, today=day
    #     )
    #
    #     if rest.status is status:
    #         return
    #
    #     self.open_rest = replace(rest, status=status)
    #     self.updated_at = at
    #
    # @staticmethod
    # def _rest_status(*, start_date: date, end_date: date, today: date) -> RestStatus:
    #     if today < start_date:
    #         return RestStatus.SCHEDULED
    #
    #     if today <= end_date:
    #         return RestStatus.ACTIVE
    #
    #     return RestStatus.COMPLETED
