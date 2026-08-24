from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from src.modules.ranking import domain


def _session(started_at: datetime, completed_at: datetime) -> domain.StudyContribution:
    return domain.StudyContribution(
        session_id=domain.SessionId(uuid4()),
        started_at=started_at,
        completed_at=completed_at,
    )


@pytest.mark.domain
def test_week_is_saturday_through_friday_in_tehran() -> None:
    window = domain.current_period_window(
        domain.LeaderboardPeriod.WEEKLY,
        at=datetime(2026, 8, 17, 8, tzinfo=UTC),
    )

    assert window.starts_at == datetime(2026, 8, 14, 20, 30, tzinfo=UTC)
    assert window.ends_at == datetime(2026, 8, 21, 20, 30, tzinfo=UTC)


@pytest.mark.domain
def test_month_and_previous_month_follow_solar_hijri_boundaries() -> None:
    at = datetime(2026, 3, 21, 8, tzinfo=UTC)

    month = domain.current_period_window(domain.LeaderboardPeriod.MONTHLY, at=at)
    previous = domain.previous_period_window(month)

    assert month.starts_at == datetime(2026, 3, 20, 20, 30, tzinfo=UTC)
    assert month.ends_at == datetime(2026, 4, 20, 20, 30, tzinfo=UTC)
    assert previous.starts_at == datetime(2026, 2, 19, 20, 30, tzinfo=UTC)
    assert previous.ends_at == month.starts_at


@pytest.mark.domain
def test_leap_esfand_month_ends_at_nowruz() -> None:
    window = domain.current_period_window(
        domain.LeaderboardPeriod.MONTHLY,
        at=datetime(2025, 3, 10, 8, tzinfo=UTC),
    )

    assert window.starts_at == datetime(2025, 2, 18, 20, 30, tzinfo=UTC)
    assert window.ends_at == datetime(2025, 3, 20, 20, 30, tzinfo=UTC)


@pytest.mark.domain
def test_study_time_is_clipped_to_period_join_and_calculation_time() -> None:
    window = domain.PeriodWindow(
        period=domain.LeaderboardPeriod.WEEKLY,
        starts_at=datetime(2026, 8, 14, 20, 30, tzinfo=UTC),
        ends_at=datetime(2026, 8, 21, 20, 30, tzinfo=UTC),
    )
    contributions = (
        _session(
            datetime(2026, 8, 15, 7, tzinfo=UTC),
            datetime(2026, 8, 15, 9, tzinfo=UTC),
        ),
        _session(
            datetime(2026, 8, 17, 9, 30, tzinfo=UTC),
            datetime(2026, 8, 17, 11, 0, 0, 900000, tzinfo=UTC),
        ),
    )

    seconds = domain.calculate_study_time_seconds(
        contributions,
        joined_at=datetime(2026, 8, 15, 8, tzinfo=UTC),
        window=window,
        calculated_at=datetime(2026, 8, 17, 10, tzinfo=UTC),
    )

    assert seconds == 90 * 60


@pytest.mark.domain
def test_consistency_counts_distinct_dates_from_the_tehran_join_date() -> None:
    window = domain.PeriodWindow(
        period=domain.LeaderboardPeriod.WEEKLY,
        starts_at=datetime(2026, 8, 14, 20, 30, tzinfo=UTC),
        ends_at=datetime(2026, 8, 21, 20, 30, tzinfo=UTC),
    )
    contributions = (
        domain.ConsistencyContribution(
            activity_date=date(2026, 8, 15), streak_days=4
        ),
        domain.ConsistencyContribution(
            activity_date=date(2026, 8, 16), streak_days=5
        ),
        domain.ConsistencyContribution(
            activity_date=date(2026, 8, 16), streak_days=5
        ),
        domain.ConsistencyContribution(
            activity_date=date(2026, 8, 18), streak_days=6
        ),
    )

    score = domain.calculate_consistency_days(
        contributions,
        joined_at=datetime(2026, 8, 16, 14, 30, tzinfo=UTC),
        window=window,
        calculated_at=datetime(2026, 8, 17, 12, tzinfo=UTC),
    )

    assert score == 1


@pytest.mark.domain
def test_competition_ranking_is_deterministic_and_includes_zero_scores() -> None:
    users = [domain.UserId(uuid4()) for _ in range(4)]
    ranked = domain.apply_competition_ranks(
        (
            domain.UserScore(user_id=users[3], score=0),
            domain.UserScore(user_id=users[1], score=20),
            domain.UserScore(user_id=users[0], score=30),
            domain.UserScore(user_id=users[2], score=20),
        )
    )

    assert [row.rank for row in ranked] == [1, 2, 2, 4]
    assert [row.user_id for row in ranked[1:3]] == sorted(users[1:3])
