from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from src.modules.gamification import domain

NOW = datetime(2026, 8, 16, 12, tzinfo=UTC)
CONSISTENCY_DEFINITIONS = (
    domain.AchievementDefinition(
        code=domain.AchievementCode.CONSISTENCY,
        level=1,
        required_progress=7,
        reward_xp=100,
    ),
    domain.AchievementDefinition(
        code=domain.AchievementCode.CONSISTENCY,
        level=2,
        required_progress=30,
        reward_xp=200,
    ),
)
REFERRAL_DEFINITIONS = (
    domain.AchievementDefinition(
        code=domain.AchievementCode.REFERRALS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    domain.AchievementDefinition(
        code=domain.AchievementCode.REFERRALS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    domain.AchievementDefinition(
        code=domain.AchievementCode.REFERRALS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
)


def profile(
    *, frozen_days: int = 2, created_at: datetime = NOW
) -> domain.UserGamification:
    return domain.UserGamification(
        user_id=domain.UserId(uuid4()),
        max_frozen_days=frozen_days,
        created_at=created_at,
    )


@pytest.mark.domain
def test_half_xp_accumulates_before_public_rounding_and_levels_can_be_crossed() -> None:
    aggregate = profile()

    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=1,
        reason="study_session_completed",
        at=NOW,
    )
    assert aggregate.total_xp_half_units == 1
    assert aggregate.public_xp == 1

    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=1999,
        reason="test",
        at=NOW,
    )

    assert aggregate.public_xp == 1000
    assert aggregate.level == 5
    level_events = [
        event for event in aggregate.events if isinstance(event, domain.UserLeveledUp)
    ]
    assert [event.new_level for event in level_events] == [2, 3, 4, 5]


@pytest.mark.domain
def test_midnight_session_is_split_across_tehran_dates() -> None:
    midnight = domain.streak_day_start_utc(date(2026, 8, 17))
    started = midnight - timedelta(minutes=10)
    completed = midnight + timedelta(minutes=10)

    assert domain.split_session_seconds(started_at=started, completed_at=completed) == {
        date(2026, 8, 16): 600,
        date(2026, 8, 17): 600,
    }


@pytest.mark.domain
def test_study_xp_floors_minutes_and_caps_four_hour_sessions() -> None:
    assert (
        domain.calculate_study_xp_half_units(
            duration_seconds=5 * 60,
            half_units_per_minute=1,
            maximum_minutes=240,
        )
        == 5
    )
    assert (
        domain.calculate_study_xp_half_units(
            duration_seconds=21 * 60 + 59,
            half_units_per_minute=1,
            maximum_minutes=240,
        )
        == 21
    )
    assert (
        domain.calculate_study_xp_half_units(
            duration_seconds=10 * 60 * 60,
            half_units_per_minute=1,
            maximum_minutes=240,
        )
        == 240
    )


@pytest.mark.domain
def test_study_streak_and_recovery_qualification_are_independent() -> None:
    assert not domain.qualifies_study_streak_date(
        cumulative_seconds=19 * 60,
        required_seconds=20 * 60,
    )
    assert domain.qualifies_study_streak_date(
        cumulative_seconds=20 * 60,
        required_seconds=20 * 60,
    )
    separate_short_sessions = (60 * 60, 60 * 60)
    assert not any(
        domain.qualifies_study_recovery_session(duration_seconds=duration)
        for duration in separate_short_sessions
    )
    assert domain.qualifies_study_recovery_session(duration_seconds=120 * 60)
    assert (
        domain.calculate_study_xp_half_units(
            duration_seconds=120 * 60,
            half_units_per_minute=1,
            maximum_minutes=240,
        )
        == 120
    )


@pytest.mark.domain
def test_frozen_day_preserves_streak_and_refill_goes_directly_to_cap() -> None:
    aggregate = profile(frozen_days=1)
    aggregate.advance_streak(day=date(2026, 8, 16), at=NOW)

    assert aggregate.consume_frozen_day(day=date(2026, 8, 17), at=NOW) is True
    assert aggregate.streak_days == 1
    assert aggregate.frozen_days == 0

    aggregate.refill_frozen_days(maximum=2, at=NOW + timedelta(days=15))
    assert aggregate.frozen_days == 2


@pytest.mark.domain
def test_consistency_achievements_are_earned_once() -> None:
    first_day = date(2026, 1, 1)
    aggregate = profile(created_at=domain.streak_day_start_utc(first_day))

    earned: list[domain.AchievementDefinition] = []
    for offset in range(30):
        at = NOW + timedelta(days=offset)
        aggregate.advance_streak(day=first_day + timedelta(days=offset), at=at)
        earned.extend(
            aggregate.evaluate_achievements(
                code=domain.AchievementCode.CONSISTENCY,
                progress=aggregate.streak_days,
                definitions=CONSISTENCY_DEFINITIONS,
                at=at,
            )
        )

    assert [(item.code, item.level) for item in earned] == [
        (domain.AchievementCode.CONSISTENCY, 1),
        (domain.AchievementCode.CONSISTENCY, 2),
    ]
    assert len(aggregate.earned_achievements) == 2


@pytest.mark.domain
def test_referral_achievements_use_supplied_database_definitions() -> None:
    aggregate = profile()
    earned: list[domain.AchievementDefinition] = []

    for offset in range(10):
        at = NOW + timedelta(minutes=offset)
        aggregate.record_activated_invite(at=at)
        earned.extend(
            aggregate.evaluate_achievements(
                code=domain.AchievementCode.REFERRALS,
                progress=aggregate.activated_invite_count,
                definitions=REFERRAL_DEFINITIONS,
                at=at,
            )
        )

    assert [(item.level, item.reward_xp) for item in earned] == [
        (1, 50),
        (2, 150),
        (3, 300),
    ]


@pytest.mark.domain
def test_rest_requires_active_streak_and_obeys_limits() -> None:
    aggregate = profile()
    with pytest.raises(domain.PlannedRestNotAllowed):
        aggregate.schedule_rest(
            rest_id=domain.RestId(uuid4()),
            start_date=date(2026, 8, 20),
            end_date=date(2026, 8, 21),
            now=NOW,
            max_days=7,
            lead_hours=24,
            cooldown_days=90,
            previous_rest_start=None,
        )

    aggregate.advance_streak(day=date(2026, 8, 16), at=NOW)
    rest = aggregate.schedule_rest(
        rest_id=domain.RestId(uuid4()),
        start_date=date(2026, 8, 20),
        end_date=date(2026, 8, 26),
        now=NOW,
        max_days=7,
        lead_hours=24,
        cooldown_days=90,
        previous_rest_start=None,
    )
    assert rest.status is domain.RestStatus.SCHEDULED


@pytest.mark.domain
def test_recovery_success_restores_exact_previous_streak() -> None:
    first_day = date(2026, 8, 1)
    aggregate = profile(
        frozen_days=0, created_at=domain.streak_day_start_utc(first_day)
    )
    for offset in range(5):
        aggregate.advance_streak(
            day=first_day + timedelta(days=offset),
            at=NOW + timedelta(days=offset),
        )
    challenge_id = domain.RecoveryChallengeId(uuid4())
    recovery = aggregate.offer_recovery(challenge_id=challenge_id, at=NOW)
    assert recovery is not None
    assert aggregate.streak_days == 0

    aggregate.accept_recovery(challenge_id=challenge_id, at=NOW + timedelta(hours=1))
    aggregate.set_recovery_progress(progress=3, at=NOW + timedelta(days=2))

    assert aggregate.streak_days == 5
    assert aggregate.open_recovery is not None
    assert aggregate.open_recovery.status is domain.RecoveryStatus.COMPLETED


@pytest.mark.domain
def test_expired_recovery_does_not_restore_streak() -> None:
    aggregate = profile(frozen_days=0)
    aggregate.advance_streak(day=date(2026, 8, 16), at=NOW)
    challenge_id = domain.RecoveryChallengeId(uuid4())
    aggregate.offer_recovery(challenge_id=challenge_id, at=NOW)

    assert aggregate.expire_recovery(at=NOW + timedelta(hours=73)) is True
    assert aggregate.streak_days == 0
    assert aggregate.open_recovery is not None
    assert aggregate.open_recovery.status is domain.RecoveryStatus.EXPIRED


@pytest.mark.domain
def test_streak_days_reconcile_chronologically_with_distinct_outcomes() -> None:
    first_day = domain.streak_date(NOW)
    aggregate = profile(frozen_days=1)

    assert (
        aggregate.reconcile_streak_day(
            day=first_day,
            qualified=True,
            paused=False,
            challenge_id=None,
            at=NOW,
        )
        is domain.StreakDayStatus.ADVANCED
    )
    assert (
        aggregate.reconcile_streak_day(
            day=first_day + timedelta(days=1),
            qualified=False,
            paused=False,
            challenge_id=None,
            at=NOW + timedelta(days=1),
        )
        is domain.StreakDayStatus.FROZEN
    )
    assert (
        aggregate.reconcile_streak_day(
            day=first_day + timedelta(days=2),
            qualified=True,
            paused=True,
            challenge_id=None,
            at=NOW + timedelta(days=2),
        )
        is domain.StreakDayStatus.PAUSED
    )
    challenge_id = domain.RecoveryChallengeId(uuid4())
    assert (
        aggregate.reconcile_streak_day(
            day=first_day + timedelta(days=3),
            qualified=False,
            paused=False,
            challenge_id=challenge_id,
            at=NOW + timedelta(days=3),
        )
        is domain.StreakDayStatus.BROKEN
    )
    assert aggregate.streak_days == 0
    assert aggregate.open_recovery is not None


@pytest.mark.domain
def test_zero_streak_miss_is_inactive_and_dates_cannot_be_skipped() -> None:
    first_day = domain.streak_date(NOW)
    aggregate = profile()

    assert (
        aggregate.reconcile_streak_day(
            day=first_day,
            qualified=False,
            paused=False,
            challenge_id=None,
            at=NOW,
        )
        is domain.StreakDayStatus.INACTIVE
    )
    with pytest.raises(domain.InvalidGamificationState):
        aggregate.reconcile_streak_day(
            day=first_day + timedelta(days=2),
            qualified=True,
            paused=False,
            challenge_id=None,
            at=NOW + timedelta(days=2),
        )
