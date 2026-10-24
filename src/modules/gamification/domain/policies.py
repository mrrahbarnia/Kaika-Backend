from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

STREAK_TIME_ZONE = ZoneInfo("Asia/Tehran")


def _validate_utc(value: datetime, *, label: str) -> None:
    offset = value.utcoffset()
    if (offset is None) or (offset.total_seconds() != 0):
        raise ValueError(f"{label} must be timezone-aware UTC")


def streak_date(value: datetime) -> date:
    _validate_utc(value, label="timestamp")

    return value.astimezone(STREAK_TIME_ZONE).date()


def streak_day_start_utc(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=STREAK_TIME_ZONE).astimezone(UTC)


def calculate_study_xp_half_units(
    *,
    duration_seconds: int,
    half_units_per_minute: int,
    maximum_minutes: int,
) -> int:
    """Calculate study XP in fixed-point half-units, floored to completed minutes and capped per session."""
    if duration_seconds < 0:
        raise ValueError("study duration cannot be negative")

    if (half_units_per_minute < 1) or (maximum_minutes < 1):
        raise ValueError("XP policy values must be positive")

    completed_minutes = duration_seconds // 60

    return min(completed_minutes, maximum_minutes) * half_units_per_minute


def qualifies_study_streak_date(
    *, cumulative_seconds: int, required_seconds: int
) -> bool:
    if cumulative_seconds < 0:
        raise ValueError("cumulative study time cannot be negative")

    if required_seconds < 1:
        raise ValueError("required study time must be positive")

    return cumulative_seconds >= required_seconds


# [v2] Rest & Recovery for streak - disabled for MVP
# def qualifies_study_recovery_session(*, duration_seconds: int) -> bool:
#     if duration_seconds < 0:
#         raise ValueError("study duration cannot be negative")
#     return duration_seconds >= 120 * 60


def split_session_seconds(
    *, started_at: datetime, completed_at: datetime
) -> dict[date, int]:
    _validate_utc(started_at, label="session start")
    _validate_utc(completed_at, label="session completion")

    if completed_at < started_at:
        raise ValueError("session completion cannot precede its start")

    result: dict[date, int] = {}
    cursor = started_at
    while cursor < completed_at:
        local_date = cursor.astimezone(STREAK_TIME_ZONE).date()
        next_midnight = streak_day_start_utc(local_date + timedelta(days=1))
        segment_end = min(next_midnight, completed_at)
        seconds = int((segment_end - cursor).total_seconds())
        result[local_date] = result.get(local_date, 0) + seconds
        cursor = segment_end
    return result
