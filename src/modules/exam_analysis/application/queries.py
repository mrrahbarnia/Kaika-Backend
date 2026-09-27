from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra import ExamAnalysisRepo
from . import errors
from .models import (
    ActorContext,
    ExamAnalysisDetailView,
    ExamAnalysisReportView,
    to_exam_analysis_detail_view,
)


class ExamAnalysisQueryService:
    def __init__(
        self,
        *,
        session_maker: async_sessionmaker[AsyncSession],
        repo: ExamAnalysisRepo,
    ) -> None:
        self._session_maker = session_maker
        self._repo = repo

    async def get_exam_analysis(
        self,
        actor: ActorContext,
        exam_analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker() as session:
            analysis = await self._repo.get_by_id(session, exam_analysis_id)
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            report_data = None
            if analysis.status is domain.ExamAnalysisStatus.COMPLETED:
                projection = await self._repo.get_report_projection(
                    session, exam_analysis_id
                )
                if projection is not None:
                    report_data = projection.report_data

            return to_exam_analysis_detail_view(analysis, report=report_data)

    async def get_completed_exam_report(
        self,
        actor: ActorContext,
        exam_analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportView:
        async with self._session_maker() as session:
            projection = await self._repo.get_report_projection(
                session, exam_analysis_id
            )
            if projection is None:
                # Distinguish between non-existent analysis and incomplete analysis
                analysis = await self._repo.get_by_id(session, exam_analysis_id)
                if analysis is None:
                    raise errors.ExamAnalysisNotFound(
                        f"exam analysis {exam_analysis_id} not found"
                    )
                raise errors.ExamAnalysisReportNotFound(
                    f"completed report for exam analysis {exam_analysis_id} not found"
                )

            if projection.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied(
                    "access denied to exam analysis report"
                )

            return ExamAnalysisReportView(
                exam_analysis_id=projection.exam_analysis_id,
                student_id=projection.student_id,
                exam_date=projection.exam_date,
                report_data=projection.report_data,
                created_at=projection.created_at,
                updated_at=projection.updated_at,
            )

    async def get_completed_analysis(
        self,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisDetailView | None:
        async with self._session_maker() as session:
            analysis = await self._repo.get_by_id(session, analysis_id)
            if analysis is None:
                return None

            report_data = None
            if analysis.status is domain.ExamAnalysisStatus.COMPLETED:
                projection = await self._repo.get_report_projection(
                    session, analysis_id
                )
                if projection is not None:
                    report_data = projection.report_data

            return to_exam_analysis_detail_view(analysis, report=report_data)

    async def get_report(
        self,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportView | None:
        async with self._session_maker() as session:
            projection = await self._repo.get_report_projection(session, analysis_id)
            if projection is None:
                return None

            return ExamAnalysisReportView(
                exam_analysis_id=projection.exam_analysis_id,
                student_id=projection.student_id,
                exam_date=projection.exam_date,
                report_data=projection.report_data,
                created_at=projection.created_at,
                updated_at=projection.updated_at,
            )
