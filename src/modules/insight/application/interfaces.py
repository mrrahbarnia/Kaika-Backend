from datetime import date
from typing import Protocol, runtime_checkable

from .. import domain
from .models import SynthesizedReportPayload


@runtime_checkable
class NarrativeSynthesizer(Protocol):
    async def synthesize(
        self,
        *,
        student_id: domain.UserId,
        period_start: date,
        period_end: date,
        sections: tuple[domain.InsightReportSection, ...],
        has_habit_telemetry: bool,
        exam_titles: tuple[str, ...] = (),
    ) -> SynthesizedReportPayload: ...
