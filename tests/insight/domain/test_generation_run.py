"""Domain tests for Slice 6 InsightGenerationRun aggregate invariants and transitions."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from src.modules.insight import domain

# 2026-10-15 12:00 UTC -> 2026-10-15 15:30 Asia/Tehran
NOW_UTC = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
TEHRAN_TODAY = date(2026, 10, 15)


def test_generation_run_request_validates_window_and_records_event() -> None:
    run_id = domain.GenerationRunId(uuid4())
    admin_id = domain.UserId(uuid4())

    # Exact 3-day inclusive window (minimum allowed) ending today in Tehran
    run = domain.InsightGenerationRun.request(
        id=run_id,
        period_start_date=date(2026, 10, 13),
        period_end_date=TEHRAN_TODAY,
        requested_by_user_id=admin_id,
        at=NOW_UTC,
    )
    assert run.status is domain.GenerationRunStatus.PENDING
    assert run.reports_created_count == 0
    assert run.nudges_emitted_count == 0
    assert run.last_processed_student_id is None

    events = run.collect_events()
    assert len(events) == 1
    ev = events[0]
    assert isinstance(ev, domain.InsightPeriodGenerationRequested)
    assert ev.run_id == run_id
    assert ev.period_start_date == date(2026, 10, 13)
    assert ev.period_end_date == TEHRAN_TODAY
    assert ev.requested_by_user_id == admin_id
    assert ev.occurred_at == NOW_UTC

    # Longer than 14 days (e.g. 21-day recovery period) is explicitly permitted (no upper cap)
    long_run = domain.InsightGenerationRun.request(
        id=domain.GenerationRunId(uuid4()),
        period_start_date=date(2026, 9, 25),
        period_end_date=TEHRAN_TODAY,
        requested_by_user_id=admin_id,
        at=NOW_UTC,
    )
    assert long_run.status is domain.GenerationRunStatus.PENDING


def test_generation_run_rejects_invalid_period_windows() -> None:
    admin_id = domain.UserId(uuid4())

    # 1. Start after end
    with pytest.raises(domain.InvalidPeriodWindowError):
        domain.InsightGenerationRun.request(
            id=domain.GenerationRunId(uuid4()),
            period_start_date=date(2026, 10, 15),
            period_end_date=date(2026, 10, 14),
            requested_by_user_id=admin_id,
            at=NOW_UTC,
        )

    # 2. Fewer than 3 inclusive days (2 days: Oct 14..15)
    with pytest.raises(domain.InvalidPeriodWindowError):
        domain.InsightGenerationRun.request(
            id=domain.GenerationRunId(uuid4()),
            period_start_date=date(2026, 10, 14),
            period_end_date=date(2026, 10, 15),
            requested_by_user_id=admin_id,
            at=NOW_UTC,
        )

    # 3. End date in the future relative to Asia/Tehran
    with pytest.raises(domain.InvalidPeriodWindowError):
        domain.InsightGenerationRun.request(
            id=domain.GenerationRunId(uuid4()),
            period_start_date=date(2026, 10, 10),
            period_end_date=date(2026, 10, 16),
            requested_by_user_id=admin_id,
            at=NOW_UTC,
        )

    # 4. Tehran midnight boundary: 2026-10-15 21:00 UTC is 2026-10-16 00:30 Tehran!
    late_utc = datetime(2026, 10, 15, 21, 0, tzinfo=UTC)
    assert domain.tehran_today(late_utc) == date(2026, 10, 16)
    run_tehran_next_day = domain.InsightGenerationRun.request(
        id=domain.GenerationRunId(uuid4()),
        period_start_date=date(2026, 10, 14),
        period_end_date=date(2026, 10, 16),
        requested_by_user_id=admin_id,
        at=late_utc,
    )
    assert run_tehran_next_day.period_end_date == date(2026, 10, 16)


def test_generation_run_lifecycle_and_chunk_cursor_progress() -> None:
    run = domain.InsightGenerationRun.request(
        id=domain.GenerationRunId(uuid4()),
        period_start_date=date(2026, 10, 1),
        period_end_date=date(2026, 10, 14),
        requested_by_user_id=domain.UserId(uuid4()),
        at=NOW_UTC,
    )
    run.mark_running(NOW_UTC)
    assert run.status is domain.GenerationRunStatus.RUNNING
    assert run.started_at == NOW_UTC

    s1 = domain.UserId(uuid4())
    s2 = domain.UserId(uuid4())
    run.record_chunk_progress(
        last_processed_student_id=s1,
        reports_created_delta=35,
        nudges_emitted_delta=15,
        at=NOW_UTC,
    )
    run.record_chunk_progress(
        last_processed_student_id=s2,
        reports_created_delta=10,
        nudges_emitted_delta=5,
        at=NOW_UTC,
    )
    assert run.last_processed_student_id == s2
    assert run.reports_created_count == 45
    assert run.nudges_emitted_count == 20

    run.mark_completed(NOW_UTC)
    completed_status: domain.GenerationRunStatus = run.status
    assert completed_status is domain.GenerationRunStatus.COMPLETED
    assert run.completed_at == NOW_UTC
    assert run.error_message is None

    # Failed state captures bounded diagnostic error message
    run2 = domain.InsightGenerationRun.request(
        id=domain.GenerationRunId(uuid4()),
        period_start_date=date(2026, 10, 1),
        period_end_date=date(2026, 10, 14),
        requested_by_user_id=domain.UserId(uuid4()),
        at=NOW_UTC,
    )
    run2.mark_running(NOW_UTC)
    run2.mark_failed(error_message="boom", at=NOW_UTC)
    assert run2.status is domain.GenerationRunStatus.FAILED
    assert run2.error_message == "boom"
