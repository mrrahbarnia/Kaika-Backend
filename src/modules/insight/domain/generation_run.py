from datetime import date, datetime

from src.shared.const import AggregateRoot

from . import errors, events, types


def tehran_today(at: datetime) -> date:
    """Returns the calendar date in Asia/Tehran for a timezone-aware datetime."""
    return at.astimezone(types.TEHRAN).date()


class InsightGenerationRun(AggregateRoot):
    """Aggregate root tracking an admin-triggered Insight report generation batch."""

    id: types.GenerationRunId
    period_start_date: date
    period_end_date: date
    requested_by_user_id: types.UserId
    status: types.GenerationRunStatus
    last_processed_student_id: types.UserId | None
    reports_created_count: int
    nudges_emitted_count: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    def __init__(
        self,
        *,
        id: types.GenerationRunId,
        period_start_date: date,
        period_end_date: date,
        requested_by_user_id: types.UserId,
        status: types.GenerationRunStatus,
        reports_created_count: int,
        nudges_emitted_count: int,
        created_at: datetime,
        updated_at: datetime,
        last_processed_student_id: types.UserId | None = None,
        error_message: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        super().__init__()
        if period_start_date > period_end_date:
            raise errors.InvalidPeriodWindowError(
                "period start date must be before or equal to period end date"
            )

        inclusive_days = (period_end_date - period_start_date).days + 1
        if inclusive_days < types.MIN_REPORT_PERIOD_DAYS:
            raise errors.InvalidPeriodWindowError(
                f"period window must cover at least {types.MIN_REPORT_PERIOD_DAYS} days"
            )

        self.id = id
        self.period_start_date = period_start_date
        self.period_end_date = period_end_date
        self.requested_by_user_id = requested_by_user_id
        self.status = status
        self.last_processed_student_id = last_processed_student_id
        self.reports_created_count = reports_created_count
        self.nudges_emitted_count = nudges_emitted_count
        self.error_message = error_message
        self.started_at = started_at
        self.completed_at = completed_at
        self.created_at = created_at
        self.updated_at = updated_at

    @classmethod
    def request(
        cls,
        *,
        id: types.GenerationRunId,
        period_start_date: date,
        period_end_date: date,
        requested_by_user_id: types.UserId,
        at: datetime,
    ) -> "InsightGenerationRun":
        today = tehran_today(at)
        if period_end_date > today:
            raise errors.InvalidPeriodWindowError(
                "period end date cannot be in the future"
            )

        run = cls(
            id=id,
            period_start_date=period_start_date,
            period_end_date=period_end_date,
            requested_by_user_id=requested_by_user_id,
            status=types.GenerationRunStatus.PENDING,
            reports_created_count=0,
            nudges_emitted_count=0,
            created_at=at,
            updated_at=at,
        )
        run._record(
            events.InsightPeriodGenerationRequested(
                run_id=id,
                period_start_date=period_start_date,
                period_end_date=period_end_date,
                requested_by_user_id=requested_by_user_id,
                occurred_at=at,
            )
        )
        return run

    def mark_running(self, at: datetime) -> None:
        if self.status is types.GenerationRunStatus.COMPLETED:
            return

        self.status = types.GenerationRunStatus.RUNNING
        if self.started_at is None:
            self.started_at = at
        self.error_message = None
        self.updated_at = at

    def record_chunk_progress(
        self,
        *,
        last_processed_student_id: types.UserId,
        reports_created_delta: int,
        nudges_emitted_delta: int,
        at: datetime,
    ) -> None:
        self.last_processed_student_id = last_processed_student_id
        self.reports_created_count += max(0, reports_created_delta)
        self.nudges_emitted_count += max(0, nudges_emitted_delta)
        self.updated_at = at

    def mark_completed(self, at: datetime) -> None:
        self.status = types.GenerationRunStatus.COMPLETED
        self.completed_at = at
        self.error_message = None
        self.updated_at = at

    def mark_failed(self, *, error_message: str, at: datetime) -> None:
        self.status = types.GenerationRunStatus.FAILED
        self.error_message = error_message[-2000:]
        self.updated_at = at
