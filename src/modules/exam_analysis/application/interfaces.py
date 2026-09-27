from typing import Protocol

from .. import domain
from .models import ExamAnalysisDetailView, ExamAnalysisReportView


class ExamAnalysisReader(Protocol):
    async def get_completed_analysis(
        self,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisDetailView | None: ...

    async def get_report(
        self,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportView | None: ...
