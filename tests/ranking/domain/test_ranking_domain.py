from datetime import UTC, datetime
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
def test_month_and_year_follow_solar_hijri_boundaries() -> None:
    at = datetime(2026, 3, 21, 8, tzinfo=UTC)

    month = domain.current_period_window(domain.LeaderboardPeriod.MONTHLY, at=at)
    year = domain.current_period_window(domain.LeaderboardPeriod.YEARLY, at=at)

    assert month.starts_at == datetime(2026, 3, 20, 20, 30, tzinfo=UTC)
    assert month.ends_at == datetime(2026, 4, 20, 20, 30, tzinfo=UTC)
    assert year.starts_at == datetime(2026, 3, 20, 20, 30, tzinfo=UTC)
    assert year.ends_at == datetime(2027, 3, 20, 20, 30, tzinfo=UTC)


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
def test_competition_ranking_is_deterministic_and_includes_zero_scores() -> None:
    users = [domain.UserId(uuid4()) for _ in range(4)]
    ranked = domain.apply_competition_ranks(
        (
            domain.UserScore(user_id=users[3], study_time_seconds=0),
            domain.UserScore(user_id=users[1], study_time_seconds=20),
            domain.UserScore(user_id=users[0], study_time_seconds=30),
            domain.UserScore(user_id=users[2], study_time_seconds=20),
        )
    )

    assert [row.rank for row in ranked] == [1, 2, 2, 4]
    assert [row.user_id for row in ranked[1:3]] == sorted(users[1:3])
