from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from src.modules.gamification import domain

NOW = datetime(2026, 8, 16, 12, tzinfo=UTC)
CONSISTENCY_DEFINITIONS = (
    domain.AchievementDefinition(
        role=domain.GamificationRole.STUDENT,
        code=domain.AchievementCode.CONSISTENCY,
        level=1,
        required_progress=7,
        reward_xp=100,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.STUDENT,
        code=domain.AchievementCode.CONSISTENCY,
        level=2,
        required_progress=30,
        reward_xp=200,
    ),
)
REFERRAL_DEFINITIONS = (
    domain.AchievementDefinition(
        role=domain.GamificationRole.STUDENT,
        code=domain.AchievementCode.REFERRALS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.STUDENT,
        code=domain.AchievementCode.REFERRALS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.STUDENT,
        code=domain.AchievementCode.REFERRALS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
)
COUNSELOR_STUDENT_DEFINITIONS = (
    domain.AchievementDefinition(
        role=domain.GamificationRole.COUNSELOR,
        code=domain.AchievementCode.STUDENTS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.COUNSELOR,
        code=domain.AchievementCode.STUDENTS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.COUNSELOR,
        code=domain.AchievementCode.STUDENTS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
)
COUNSELOR_REFERRAL_DEFINITIONS = (
    domain.AchievementDefinition(
        role=domain.GamificationRole.COUNSELOR,
        code=domain.AchievementCode.REFERRALS,
        level=1,
        required_progress=1,
        reward_xp=50,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.COUNSELOR,
        code=domain.AchievementCode.REFERRALS,
        level=2,
        required_progress=5,
        reward_xp=150,
    ),
    domain.AchievementDefinition(
        role=domain.GamificationRole.COUNSELOR,
        code=domain.AchievementCode.REFERRALS,
        level=3,
        required_progress=10,
        reward_xp=300,
    ),
)


def profile(
    *,
    role: domain.GamificationRole = domain.GamificationRole.STUDENT,
    frozen_days: int = 2,
    created_at: datetime = NOW,
) -> domain.UserGamification:
    return domain.UserGamification(
        user_id=domain.UserId(uuid4()),
        role=role,
        max_frozen_days=frozen_days,
        created_at=created_at,
    )


@pytest.mark.domain
def test_half_xp_accumulates_before_public_rounding_and_levels_can_be_crossed() -> None:
    aggregate = profile()

    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=1,
        reason=domain.XPGrantReason.STUDY_SESSION_COMPLETED,
        at=NOW,
    )
    assert aggregate.total_xp_half_units == 1
    assert aggregate.public_xp == 1

    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=1999,
        reason=domain.XPGrantReason.EXAM_ANALYSIS_COMPLETED,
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
    # [v2] Rest & Recovery for streak - disabled for MVP
    # separate_short_sessions = (60 * 60, 60 * 60)
    # assert not any(
    #     domain.qualifies_study_recovery_session(duration_seconds=duration)
    #     for duration in separate_short_sessions
    # )
    # assert domain.qualifies_study_recovery_session(duration_seconds=120 * 60)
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


# [v2] Rest & Recovery for streak - disabled for MVP
# @pytest.mark.domain
# def test_rest_requires_active_streak_and_obeys_limits() -> None:
#     aggregate = profile()
#     with pytest.raises(domain.PlannedRestNotAllowed):
#         aggregate.schedule_rest(
#             rest_id=domain.RestId(uuid4()),
#             start_date=date(2026, 8, 20),
#             end_date=date(2026, 8, 21),
#             now=NOW,
#             max_days=7,
#             lead_hours=24,
#             cooldown_days=90,
#             previous_rest_start=None,
#         )
#
#     aggregate.advance_streak(day=date(2026, 8, 16), at=NOW)
#     rest = aggregate.schedule_rest(
#         rest_id=domain.RestId(uuid4()),
#         start_date=date(2026, 8, 20),
#         end_date=date(2026, 8, 26),
#         now=NOW,
#         max_days=7,
#         lead_hours=24,
#         cooldown_days=90,
#         previous_rest_start=None,
#     )
#     assert rest.status is domain.RestStatus.SCHEDULED
#
#
# @pytest.mark.domain
# def test_recovery_success_restores_exact_previous_streak() -> None:
#     first_day = date(2026, 8, 1)
#     aggregate = profile(
#         frozen_days=0, created_at=domain.streak_day_start_utc(first_day)
#     )
#     for offset in range(5):
#         aggregate.advance_streak(
#             day=first_day + timedelta(days=offset),
#             at=NOW + timedelta(days=offset),
#         )
#     challenge_id = domain.RecoveryChallengeId(uuid4())
#     recovery = aggregate.offer_recovery(challenge_id=challenge_id, at=NOW)
#     assert recovery is not None
#     assert aggregate.streak_days == 0
#
#     aggregate.accept_recovery(challenge_id=challenge_id, at=NOW + timedelta(hours=1))
#     aggregate.set_recovery_progress(progress=3, at=NOW + timedelta(days=2))
#
#     assert aggregate.streak_days == 5
#     assert aggregate.open_recovery is not None
#     assert aggregate.open_recovery.status is domain.RecoveryStatus.COMPLETED
#
#
# @pytest.mark.domain
# def test_expired_recovery_does_not_restore_streak() -> None:
#     aggregate = profile(frozen_days=0)
#     aggregate.advance_streak(day=date(2026, 8, 16), at=NOW)
#     challenge_id = domain.RecoveryChallengeId(uuid4())
#     aggregate.offer_recovery(challenge_id=challenge_id, at=NOW)
#
#     assert aggregate.expire_recovery(at=NOW + timedelta(hours=73)) is True
#     assert aggregate.streak_days == 0
#     assert aggregate.open_recovery is not None
#     assert aggregate.open_recovery.status is domain.RecoveryStatus.EXPIRED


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
    # [v2] Rest & Recovery for streak - disabled for MVP
    # assert (
    #     aggregate.reconcile_streak_day(
    #         day=first_day + timedelta(days=2),
    #         qualified=True,
    #         paused=True,
    #         challenge_id=None,
    #         at=NOW + timedelta(days=2),
    #     )
    #     is domain.StreakDayStatus.PAUSED
    # )
    # challenge_id = domain.RecoveryChallengeId(uuid4())
    assert (
        aggregate.reconcile_streak_day(
            day=first_day + timedelta(days=2),  # consecutive day
            qualified=False,
            paused=False,
            challenge_id=None,
            at=NOW + timedelta(days=2),
        )
        is domain.StreakDayStatus.BROKEN
    )
    assert aggregate.streak_days == 0
    # [v2] assert aggregate.open_recovery is not None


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


@pytest.mark.domain
def test_counselor_level_progression_with_lower_xp_thresholds() -> None:
    aggregate = profile(role=domain.GamificationRole.COUNSELOR, frozen_days=0)
    assert aggregate.level == 1
    assert aggregate.frozen_days == 0

    # 25 XP (50 half units) -> Level 2
    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=50,
        reason=domain.XPGrantReason.ACHIEVEMENT_REWARD,
        at=NOW,
    )
    assert aggregate.public_xp == 25
    assert aggregate.level == 2

    # Another 25 XP (50 total public XP) -> Level 3
    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=50,
        reason=domain.XPGrantReason.ACHIEVEMENT_REWARD,
        at=NOW + timedelta(minutes=1),
    )
    assert aggregate.public_xp == 50
    assert aggregate.level == 3

    # Another 100 XP (150 total public XP) -> Level 4
    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=200,
        reason=domain.XPGrantReason.ACHIEVEMENT_REWARD,
        at=NOW + timedelta(minutes=2),
    )
    assert aggregate.public_xp == 150
    assert aggregate.level == 4

    # Another 150 XP (300 total public XP) -> Level 5
    aggregate.grant_xp(
        transaction_id=domain.XPTransactionId(uuid4()),
        amount_half_units=300,
        reason=domain.XPGrantReason.ACHIEVEMENT_REWARD,
        at=NOW + timedelta(minutes=3),
    )
    assert aggregate.public_xp == 300
    assert aggregate.level == 5

    level_events = [
        event for event in aggregate.events if isinstance(event, domain.UserLeveledUp)
    ]
    assert [event.new_level for event in level_events] == [2, 3, 4, 5]


@pytest.mark.domain
def test_counselor_cannot_reconcile_streaks_or_modify_frozen_days() -> None:
    aggregate = profile(role=domain.GamificationRole.COUNSELOR, frozen_days=0)

    with pytest.raises(domain.RoleActionNotAllowed):
        aggregate.reconcile_streak_day(
            day=domain.streak_date(NOW),
            qualified=True,
            paused=False,
            challenge_id=None,
            at=NOW,
        )

    assert aggregate.consume_frozen_day(day=domain.streak_date(NOW), at=NOW) is False
    aggregate.refill_frozen_days(maximum=5, at=NOW)
    assert aggregate.frozen_days == 0


@pytest.mark.domain
def test_counselor_student_achievements_milestones() -> None:
    aggregate = profile(role=domain.GamificationRole.COUNSELOR, frozen_days=0)
    earned: list[domain.AchievementDefinition] = []

    for offset in range(10):
        at = NOW + timedelta(minutes=offset)
        aggregate.record_assigned_student(at=at)
        earned.extend(
            aggregate.evaluate_achievements(
                code=domain.AchievementCode.STUDENTS,
                progress=aggregate.peak_student_count,
                definitions=COUNSELOR_STUDENT_DEFINITIONS,
                at=at,
            )
        )

    assert aggregate.current_student_count == 10
    assert aggregate.peak_student_count == 10
    assert [(item.level, item.reward_xp) for item in earned] == [
        (1, 50),
        (2, 150),
        (3, 300),
    ]


@pytest.mark.domain
def test_counselor_student_disconnection_decrements_current_and_preserves_peak() -> None:
    aggregate = profile(role=domain.GamificationRole.COUNSELOR, frozen_days=0)
    assert aggregate.current_student_count == 0
    assert aggregate.peak_student_count == 0

    aggregate.record_assigned_student(at=NOW)
    aggregate.record_assigned_student(at=NOW + timedelta(minutes=1))
    aggregate.record_assigned_student(at=NOW + timedelta(minutes=2))
    assert aggregate.current_student_count == 3
    assert aggregate.peak_student_count == 3

    # Disconnect 1 student
    aggregate.record_disconnected_student(at=NOW + timedelta(minutes=3))
    assert aggregate.current_student_count == 2
    assert aggregate.peak_student_count == 3

    # Disconnect another student
    aggregate.record_disconnected_student(at=NOW + timedelta(minutes=4))
    assert aggregate.current_student_count == 1
    assert aggregate.peak_student_count == 3

    # Add 1 student -> current = 2, peak is still 3
    aggregate.record_assigned_student(at=NOW + timedelta(minutes=5))
    assert aggregate.current_student_count == 2
    assert aggregate.peak_student_count == 3

    # Add 2 more students -> current = 4, peak advances to 4
    aggregate.record_assigned_student(at=NOW + timedelta(minutes=6))
    aggregate.record_assigned_student(at=NOW + timedelta(minutes=7))
    assert aggregate.current_student_count == 4
    assert aggregate.peak_student_count == 4


@pytest.mark.domain
def test_student_cannot_record_assigned_students() -> None:
    aggregate = profile(role=domain.GamificationRole.STUDENT)

    with pytest.raises(domain.RoleActionNotAllowed):
        aggregate.record_assigned_student(at=NOW)


@pytest.mark.domain
def test_student_cannot_record_disconnected_students() -> None:
    aggregate = profile(role=domain.GamificationRole.STUDENT)

    with pytest.raises(domain.RoleActionNotAllowed):
        aggregate.record_disconnected_student(at=NOW)


@pytest.mark.domain
def test_role_scoped_achievements_only_evaluate_for_matching_role() -> None:
    counselor = profile(role=domain.GamificationRole.COUNSELOR, frozen_days=0)
    earned = counselor.evaluate_achievements(
        code=domain.AchievementCode.CONSISTENCY,
        progress=7,
        definitions=CONSISTENCY_DEFINITIONS,
        at=NOW,
    )
    assert earned == ()

    student = profile(role=domain.GamificationRole.STUDENT)
    student_earned = student.evaluate_achievements(
        code=domain.AchievementCode.STUDENTS,
        progress=5,
        definitions=COUNSELOR_STUDENT_DEFINITIONS,
        at=NOW,
    )
    assert student_earned == ()


@pytest.mark.domain
def test_longest_streak_days_tracks_maximum_and_persists_after_reset() -> None:
    aggregate = profile(frozen_days=0)
    assert aggregate.streak_days == 0
    assert aggregate.longest_streak_days == 0

    base_day = domain.streak_date(NOW)
    aggregate.advance_streak(day=base_day, at=NOW)
    assert aggregate.streak_days == 1
    assert aggregate.longest_streak_days == 1

    aggregate.advance_streak(day=base_day + timedelta(days=1), at=NOW)
    assert aggregate.streak_days == 2
    assert aggregate.longest_streak_days == 2

    # Break the streak (qualified=False with 0 frozen days)
    status = aggregate.reconcile_streak_day(
        day=base_day + timedelta(days=2),
        qualified=False,
        at=NOW,
    )
    assert status is domain.StreakDayStatus.BROKEN
    assert aggregate.streak_days == 0
    assert aggregate.longest_streak_days == 2

    # Advance again to 1 day; record should still be 2
    aggregate.advance_streak(day=base_day + timedelta(days=3), at=NOW)
    assert aggregate.streak_days == 1
    assert aggregate.longest_streak_days == 2

    # Advance to 3 days; record should update to 3
    aggregate.advance_streak(day=base_day + timedelta(days=4), at=NOW)
    aggregate.advance_streak(day=base_day + timedelta(days=5), at=NOW)
    assert aggregate.streak_days == 3
    assert aggregate.longest_streak_days == 3


@pytest.mark.domain
def test_rehydrate_validates_longest_streak_ge_current_streak() -> None:
    # Valid: longest >= streak
    aggregate = domain.UserGamification.rehydrate(
        user_id=domain.UserId(uuid4()),
        role=domain.GamificationRole.STUDENT,
        total_xp_half_units=0,
        level=1,
        streak_days=5,
        longest_streak_days=10,
        activated_invite_count=0,
        current_student_count=0,
        peak_student_count=0,
        frozen_days=2,
        last_finalized_date=date(2026, 8, 15),
        last_reconciled_date=date(2026, 8, 15),
        created_at=NOW,
        updated_at=NOW,
    )
    assert aggregate.streak_days == 5
    assert aggregate.longest_streak_days == 10

    # Invalid: longest < streak
    with pytest.raises(domain.InvalidGamificationState):
        domain.UserGamification.rehydrate(
            user_id=domain.UserId(uuid4()),
            role=domain.GamificationRole.STUDENT,
            total_xp_half_units=0,
            level=1,
            streak_days=5,
            longest_streak_days=4,
            activated_invite_count=0,
            current_student_count=0,
            peak_student_count=0,
            frozen_days=2,
            last_finalized_date=date(2026, 8, 15),
            last_reconciled_date=date(2026, 8, 15),
            created_at=NOW,
            updated_at=NOW,
        )


@pytest.mark.domain
def test_rehydrate_validates_counselor_peak_ge_current() -> None:
    # Valid: peak >= current
    aggregate = domain.UserGamification.rehydrate(
        user_id=domain.UserId(uuid4()),
        role=domain.GamificationRole.COUNSELOR,
        total_xp_half_units=0,
        level=1,
        streak_days=0,
        longest_streak_days=0,
        activated_invite_count=0,
        current_student_count=3,
        peak_student_count=5,
        frozen_days=0,
        last_finalized_date=date(2026, 8, 15),
        last_reconciled_date=date(2026, 8, 15),
        created_at=NOW,
        updated_at=NOW,
    )
    assert aggregate.current_student_count == 3
    assert aggregate.peak_student_count == 5

    # Invalid: peak < current
    with pytest.raises(domain.InvalidGamificationState):
        domain.UserGamification.rehydrate(
            user_id=domain.UserId(uuid4()),
            role=domain.GamificationRole.COUNSELOR,
            total_xp_half_units=0,
            level=1,
            streak_days=0,
            longest_streak_days=0,
            activated_invite_count=0,
            current_student_count=5,
            peak_student_count=4,
            frozen_days=0,
            last_finalized_date=date(2026, 8, 15),
            last_reconciled_date=date(2026, 8, 15),
            created_at=NOW,
            updated_at=NOW,
        )


@pytest.mark.domain
def test_exam_analysis_completed_xp_grant_records_event_with_enum_reason() -> None:
    aggregate = profile()
    tx_id = domain.XPTransactionId(uuid4())

    aggregate.grant_xp(
        transaction_id=tx_id,
        amount_half_units=100,
        reason=domain.XPGrantReason.EXAM_ANALYSIS_COMPLETED,
        at=NOW,
    )

    assert aggregate.total_xp_half_units == 100
    assert aggregate.public_xp == 50
    assert aggregate.level == 2

    xp_events = [
        event for event in aggregate.events if isinstance(event, domain.XPGranted)
    ]
    assert len(xp_events) == 1
    assert xp_events[0].transaction_id == tx_id
    assert xp_events[0].amount_half_units == 100
    assert xp_events[0].reason is domain.XPGrantReason.EXAM_ANALYSIS_COMPLETED


@pytest.mark.domain
def test_record_study_session_increments_total_study_seconds() -> None:
    aggregate = profile(role=domain.GamificationRole.STUDENT)
    assert aggregate.total_study_seconds == 0

    aggregate.record_study_session(duration_seconds=1800, at=NOW)
    assert aggregate.total_study_seconds == 1800

    aggregate.record_study_session(duration_seconds=1200, at=NOW + timedelta(hours=1))
    assert aggregate.total_study_seconds == 3000


@pytest.mark.domain
def test_record_study_session_validations() -> None:
    student = profile(role=domain.GamificationRole.STUDENT)
    with pytest.raises(domain.InvalidGamificationState):
        student.record_study_session(duration_seconds=-10, at=NOW)

    counselor = profile(role=domain.GamificationRole.COUNSELOR)
    with pytest.raises(domain.RoleActionNotAllowed):
        counselor.record_study_session(duration_seconds=1800, at=NOW)


@pytest.mark.domain
def test_rehydrate_with_total_study_seconds() -> None:
    rehydrated = domain.UserGamification.rehydrate(
        user_id=domain.UserId(uuid4()),
        role=domain.GamificationRole.STUDENT,
        total_xp_half_units=0,
        level=1,
        streak_days=0,
        longest_streak_days=0,
        activated_invite_count=0,
        current_student_count=0,
        peak_student_count=0,
        total_study_seconds=3600,
        frozen_days=2,
        last_finalized_date=date(2026, 8, 15),
        last_reconciled_date=date(2026, 8, 15),
        created_at=NOW,
        updated_at=NOW,
    )
    assert rehydrated.total_study_seconds == 3600

    with pytest.raises(domain.InvalidGamificationState):
        domain.UserGamification.rehydrate(
            user_id=domain.UserId(uuid4()),
            role=domain.GamificationRole.STUDENT,
            total_xp_half_units=0,
            level=1,
            streak_days=0,
            longest_streak_days=0,
            activated_invite_count=0,
            current_student_count=0,
            peak_student_count=0,
            total_study_seconds=-1,
            frozen_days=2,
            last_finalized_date=date(2026, 8, 15),
            last_reconciled_date=date(2026, 8, 15),
            created_at=NOW,
            updated_at=NOW,
        )


