from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from persiantools.jdatetime import JalaliDate

from . import errors
from .models import (
    LeaderboardPeriod,
    PeriodWindow,
    RankedUserScore,
    StudyContribution,
    UserScore,
)

TEHRAN_TIMEZONE_NAME = "Asia/Tehran"
TEHRAN_TIMEZONE = ZoneInfo(TEHRAN_TIMEZONE_NAME)


def current_period_window(
    period: LeaderboardPeriod, *, at: datetime
) -> PeriodWindow:
    _validate_utc(at)
    local_date = at.astimezone(TEHRAN_TIMEZONE).date()
    jalali_date = _jalali_from_gregorian(local_date)

    if period is LeaderboardPeriod.WEEKLY:
        starts_on = local_date - timedelta(days=jalali_date.weekday())
        ends_on = starts_on + timedelta(days=7)
    elif period is LeaderboardPeriod.MONTHLY:
        starts_on = _jalali_date(
            jalali_date.year, jalali_date.month, 1
        ).to_gregorian()
        next_year = jalali_date.year + int(jalali_date.month == 12)
        next_month = 1 if jalali_date.month == 12 else jalali_date.month + 1
        ends_on = _jalali_date(next_year, next_month, 1).to_gregorian()
    else:
        starts_on = _jalali_date(jalali_date.year, 1, 1).to_gregorian()
        ends_on = _jalali_date(jalali_date.year + 1, 1, 1).to_gregorian()

    return PeriodWindow(
        period=period,
        starts_at=_local_midnight_utc(starts_on),
        ends_at=_local_midnight_utc(ends_on),
    )


def calculate_study_time_seconds(
    contributions: tuple[StudyContribution, ...],
    *,
    joined_at: datetime,
    window: PeriodWindow,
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


def apply_competition_ranks(scores: tuple[UserScore, ...]) -> tuple[RankedUserScore, ...]:
    ordered = sorted(scores, key=lambda score: (-score.study_time_seconds, score.user_id))
    ranked: list[RankedUserScore] = []
    previous_score: int | None = None
    current_rank = 0
    for position, score in enumerate(ordered, start=1):
        if score.study_time_seconds != previous_score:
            current_rank = position
            previous_score = score.study_time_seconds
        ranked.append(
            RankedUserScore(
                rank=current_rank,
                user_id=score.user_id,
                study_time_seconds=score.study_time_seconds,
            )
        )
    return tuple(ranked)


def _local_midnight_utc(value: date) -> datetime:
    return datetime.combine(value, time.min, tzinfo=TEHRAN_TIMEZONE).astimezone(UTC)


def _jalali_from_gregorian(value: date) -> JalaliDate:
    return JalaliDate(value)  # type: ignore[no-untyped-call]


def _jalali_date(year: int, month: int, day: int) -> JalaliDate:
    return JalaliDate(year, month, day)  # type: ignore[no-untyped-call]


def _validate_utc(value: datetime) -> None:
    offset = value.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise errors.InvalidRankingTimestamp(
            "ranking timestamps must be timezone-aware UTC"
        )
