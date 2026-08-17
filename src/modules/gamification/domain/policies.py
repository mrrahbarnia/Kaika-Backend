from datetime import UTC, date, datetime, time, timedelta


def calculate_study_xp_half_units(
    *,
    duration_seconds: int,
    half_units_per_minute: int,
    maximum_minutes: int,
) -> int:
    if duration_seconds < 0:
        raise ValueError("study duration cannot be negative")
    if half_units_per_minute < 1 or maximum_minutes < 1:
        raise ValueError("XP policy values must be positive")
    completed_minutes = duration_seconds // 60
    return min(completed_minutes, maximum_minutes) * half_units_per_minute


def split_session_seconds(
    *, started_at: datetime, completed_at: datetime
) -> dict[date, int]:
    started_offset = started_at.utcoffset()
    if started_offset is None or started_offset.total_seconds() != 0:
        raise ValueError("session start must be timezone-aware UTC")
    completed_offset = completed_at.utcoffset()
    if completed_offset is None or completed_offset.total_seconds() != 0:
        raise ValueError("session completion must be timezone-aware UTC")
    if completed_at < started_at:
        raise ValueError("session completion cannot precede its start")
    result: dict[date, int] = {}
    cursor = started_at
    while cursor < completed_at:
        next_midnight = datetime.combine(
            cursor.date() + timedelta(days=1), time.min, tzinfo=UTC
        )
        segment_end = min(next_midnight, completed_at)
        seconds = int((segment_end - cursor).total_seconds())
        result[cursor.date()] = result.get(cursor.date(), 0) + seconds
        cursor = segment_end
    return result

