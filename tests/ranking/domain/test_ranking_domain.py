from datetime import UTC, date, datetime
from decimal import Decimal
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
    window = domain.current_week_window(at=datetime(2026, 8, 17, 8, tzinfo=UTC))

    assert window.starts_at == datetime(2026, 8, 14, 20, 30, tzinfo=UTC)
    assert window.ends_at == datetime(2026, 8, 21, 20, 30, tzinfo=UTC)


@pytest.mark.domain
def test_previous_week_precedes_current_week() -> None:
    current = domain.current_week_window(at=datetime(2026, 8, 15, 8, tzinfo=UTC))
    previous = domain.previous_week_window(current)

    assert current.starts_at == datetime(2026, 8, 14, 20, 30, tzinfo=UTC)
    assert previous.starts_at == datetime(2026, 8, 7, 20, 30, tzinfo=UTC)
    assert previous.ends_at == current.starts_at


@pytest.mark.domain
def test_corresponding_previous_week_preserves_tehran_weekday_and_time() -> None:
    previous = domain.corresponding_previous_week_at(
        at=datetime(2026, 8, 17, 12, 15, tzinfo=UTC)
    )

    assert previous == datetime(2026, 8, 10, 12, 15, tzinfo=UTC)


@pytest.mark.domain
@pytest.mark.parametrize(
    ("current_score", "previous_score", "expected"),
    (
        (10, 1, Decimal(90)),
        (1, 10, Decimal(-90)),
        (1, 0, Decimal(100)),
        (0, 1, Decimal(-100)),
        (0, 0, Decimal(0)),
    ),
)
def test_metric_progression_is_bounded_and_symmetric(
    current_score: int,
    previous_score: int,
    expected: Decimal,
) -> None:
    assert (
        domain.calculate_metric_progression(
            current_score=current_score,
            previous_score=previous_score,
        )
        == expected
    )


@pytest.mark.domain
def test_progression_combines_global_weights() -> None:
    study_progression = domain.calculate_metric_progression(
        current_score=10, previous_score=1
    )
    consistency_progression = domain.calculate_metric_progression(
        current_score=1, previous_score=2
    )
    score = domain.calculate_progression_score(
        study_time_progression=study_progression,
        consistency_progression=consistency_progression,
    )

    assert score == 48


@pytest.mark.domain
def test_progression_rounds_halves_away_from_zero() -> None:
    assert (
        domain.calculate_progression_score(
            study_time_progression=Decimal("1.4"),
            consistency_progression=Decimal(0),
        )
        == 1
    )
    assert (
        domain.calculate_progression_score(
            study_time_progression=Decimal("-1.4"),
            consistency_progression=Decimal(0),
        )
        == -1
    )


@pytest.mark.domain
def test_progression_requires_any_nonzero_previous_metric() -> None:
    assert not domain.has_progression_baseline((0, 0))
    assert domain.has_progression_baseline((3600, 0))
    assert domain.has_progression_baseline((0, 1))


@pytest.mark.domain
def test_competition_ranking_supports_signed_progression_ties() -> None:
    users = [domain.UserId(uuid4()) for _ in range(4)]

    ranked = domain.apply_competition_ranks(
        (
            domain.UserScore(user_id=users[0], score=50),
            domain.UserScore(user_id=users[1], score=0),
            domain.UserScore(user_id=users[2], score=-50),
            domain.UserScore(user_id=users[3], score=-50),
        )
    )

    assert [row.rank for row in ranked] == [1, 2, 3, 3]
    assert [row.score for row in ranked] == [50, 0, -50, -50]


@pytest.mark.domain
def test_study_time_is_clipped_to_week_join_and_calculation_time() -> None:
    window = domain.WeekWindow(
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
    window = domain.WeekWindow(
        starts_at=datetime(2026, 8, 14, 20, 30, tzinfo=UTC),
        ends_at=datetime(2026, 8, 21, 20, 30, tzinfo=UTC),
    )
    contributions = (
        domain.ConsistencyContribution(activity_date=date(2026, 8, 15), streak_days=4),
        domain.ConsistencyContribution(activity_date=date(2026, 8, 16), streak_days=5),
        domain.ConsistencyContribution(activity_date=date(2026, 8, 16), streak_days=5),
        domain.ConsistencyContribution(activity_date=date(2026, 8, 18), streak_days=6),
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


@pytest.mark.domain
def test_user_progression_metrics_requires_baseline() -> None:
    metrics = domain.calculate_user_progression_metrics(
        current_study_seconds=3600,
        previous_study_seconds=0,
        current_consistent_days=2,
        previous_consistent_days=0,
    )
    assert not metrics.is_eligible
    assert metrics.progression_score is None
    assert metrics.current_study_time_seconds is None


@pytest.mark.domain
def test_user_progression_metrics_calculates_breakdown_and_score() -> None:
    metrics = domain.calculate_user_progression_metrics(
        current_study_seconds=7200,
        previous_study_seconds=3600,
        current_consistent_days=3,
        previous_consistent_days=2,
    )
    assert metrics.is_eligible
    assert metrics.current_study_time_seconds == 7200
    assert metrics.previous_study_time_seconds == 3600
    assert metrics.current_consistent_days == 3
    assert metrics.previous_consistent_days == 2
    assert metrics.progression_score == 45
