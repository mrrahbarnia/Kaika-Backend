from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from . import errors, types


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(kw_only=True)
class PeriodWindow:
    id: types.PeriodWindowId
    start_date: date
    end_date: date
    max_exams: int
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        self.validate(
            start_date=self.start_date,
            end_date=self.end_date,
            max_exams=self.max_exams,
        )

    @staticmethod
    def validate(*, start_date: date, end_date: date, max_exams: int) -> None:
        if start_date > end_date or max_exams <= 0:
            raise errors.InvalidPeriodWindow()

    def contains(self, target_date: date) -> bool:
        return self.start_date <= target_date <= self.end_date

    def assert_has_capacity(self, *, existing_exam_count: int) -> None:
        if existing_exam_count >= self.max_exams:
            raise errors.ExamAnalysisQuotaExceeded(
                f"exam creation limit of {self.max_exams} for period "
                f"{self.start_date} to {self.end_date} has been reached"
            )

    def overlaps(self, other_start: date, other_end: date) -> bool:
        return self.start_date <= other_end and other_start <= self.end_date
