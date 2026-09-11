from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from . import errors
from .models import (
    ConsistencyContribution,
    ProgressionMetricWeight,
    RankedUserScore,
    StudyContribution,
    UserScore,
    WeekWindow,
)

TEHRAN_TIMEZONE_NAME = "Asia/Tehran"
TEHRAN_TIMEZONE = ZoneInfo(TEHRAN_TIMEZONE_NAME)


def current_week_window(*, at: datetime) -> WeekWindow:
    _validate_utc(at)
    local_date = at.astimezone(TEHRAN_TIMEZONE).date()
    days_since_saturday = (local_date.weekday() - 5) % 7
    starts_on = local_date - timedelta(days=days_since_saturday)
    ends_on = starts_on + timedelta(days=7)

    return WeekWindow(
        starts_at=_local_midnight_utc(starts_on),
        ends_at=_local_midnight_utc(ends_on),
    )


def previous_week_window(window: WeekWindow) -> WeekWindow:
    return current_week_window(at=window.starts_at - timedelta(microseconds=1))


def corresponding_previous_week_at(*, at: datetime) -> datetime:
    _validate_utc(at)
    local_at = at.astimezone(TEHRAN_TIMEZONE)
    return (local_at - timedelta(days=7)).astimezone(UTC)


def calculate_metric_progression(
    *, current_score: int, previous_score: int
) -> Decimal:
    if (current_score < 0) or (previous_score < 0):
        raise ValueError("progression inputs cannot be negative")
    denominator = max(current_score, previous_score)
    if denominator == 0:
        return Decimal(0)
    return (
        Decimal(100) * Decimal(current_score - previous_score) / Decimal(denominator)
    )


def has_progression_baseline(previous_scores: tuple[int, ...]) -> bool:
    if any(score < 0 for score in previous_scores):
        raise ValueError("progression baselines cannot be negative")
    return any(score > 0 for score in previous_scores)


def validate_progression_weights(
    weights: tuple[ProgressionMetricWeight, ...],
) -> None:
    if not weights:
        raise ValueError("progression requires at least one enabled metric")
    if len({weight.kind for weight in weights}) != len(weights):
        raise ValueError("progression metric kinds must be unique")
    if sum(weight.weight_basis_points for weight in weights) != 10_000:
        raise ValueError("progression metric weights must total 10000 basis points")


def calculate_progression_score(
    metrics: tuple[tuple[ProgressionMetricWeight, int, int], ...],
) -> int:
    weights = tuple(metric[0] for metric in metrics)
    validate_progression_weights(weights)
    weighted_score = sum(
        (
            calculate_metric_progression(
                current_score=current_score,
                previous_score=previous_score,
            )
            * weight.weight_basis_points
            for weight, current_score, previous_score in metrics
        ),
        start=Decimal(0),
    ) / Decimal(10_000)
    return int(weighted_score.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def calculate_study_time_seconds(
    contributions: tuple[StudyContribution, ...],
    *,
    joined_at: datetime,
    window: WeekWindow,
    calculated_at: datetime,
) -> int:
    _validate_utc(joined_at)
    _validate_utc(calculated_at)
    upper_bound = min(window.ends_at, calculated_at)
    total_seconds = 0.0
    for contribution in contributions:
        starts_at = max(contribution.started_at, joined_at, window.starts_at)
        ends_at = min(contribution.completed_at, upper_bound)
        if ends_at > starts_at:
            total_seconds += (ends_at - starts_at).total_seconds()
    return int(total_seconds)


def calculate_consistency_days(
    contributions: tuple[ConsistencyContribution, ...],
    *,
    joined_at: datetime,
    window: WeekWindow,
    calculated_at: datetime,
) -> int:
    _validate_utc(joined_at)
    _validate_utc(calculated_at)
    starts_on = window.starts_at.astimezone(TEHRAN_TIMEZONE).date()
    ends_on = window.ends_at.astimezone(TEHRAN_TIMEZONE).date()
    joined_on = joined_at.astimezone(TEHRAN_TIMEZONE).date()
    calculated_on = calculated_at.astimezone(TEHRAN_TIMEZONE).date()
    eligible_start = max(starts_on, joined_on)
    return len(
        {
            contribution.activity_date
            for contribution in contributions
            if eligible_start <= contribution.activity_date < ends_on
            and contribution.activity_date <= calculated_on
        }
    )


def apply_competition_ranks(
    scores: tuple[UserScore, ...],
) -> tuple[RankedUserScore, ...]:
    ordered = sorted(scores, key=lambda score: (-score.score, score.user_id))
    ranked: list[RankedUserScore] = []
    previous_score: int | None = None
    current_rank = 0
    for position, score in enumerate(ordered, start=1):
        if score.score != previous_score:
            current_rank = position
            previous_score = score.score
        ranked.append(
            RankedUserScore(
                rank=current_rank,
                user_id=score.user_id,
                score=score.score,
            )
        )
    return tuple(ranked)


def _local_midnight_utc(value: date) -> datetime:
    return datetime.combine(value, time.min, tzinfo=TEHRAN_TIMEZONE).astimezone(UTC)


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise errors.InvalidRankingTimestamp(
            "ranking timestamps must be timezone-aware UTC"
        )
