from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup

from .. import domain
from ..infra import PostgresInsightRepository
from . import errors, models


class InsightQueryService:
    def __init__(
        self,
        *,
        repo: PostgresInsightRepository,
        session_maker: async_sessionmaker[AsyncSession],
        counselor_lookup: CounselorAssignmentLookup,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._counselor_lookup = counselor_lookup

    async def get_student_reports(
        self,
        *,
        student_id: domain.UserId,
        limit: int = 20,
        before_date: date | None = None,
        before_id: domain.InsightReportId | None = None,
    ) -> list[models.StudentReportSummaryView]:
        async with self._session_maker() as session:
            records = await self._repo.list_reports_by_student(
                session,
                student_id=student_id,
                limit=limit,
                before_date=before_date,
                before_id=before_id,
            )

            views: list[models.StudentReportSummaryView] = []
            for r in records:
                if r.status not in (
                    domain.InsightReportStatus.PUBLISHED,
                    domain.InsightReportStatus.EXPIRED_AUTO_PUBLISHED,
                ):
                    continue

                views.append(
                    models.StudentReportSummaryView(
                        id=r.id,
                        period_start_date=r.period_start_date,
                        period_end_date=r.period_end_date,
                        status=r.status,
                        has_habit_telemetry=r.has_habit_telemetry,
                        total_superpowers=0,
                        total_bottlenecks=0,
                        published_at=r.published_at,
                    )
                )
            return views

    async def get_student_report_detail(
        self,
        *,
        report_id: domain.InsightReportId,
        student_id: domain.UserId,
    ) -> models.StudentReportDetailView:
        async with self._session_maker() as session:
            record = await self._repo.get_report_by_id(session, id=report_id)
            if record is None or record.student_id != student_id:
                raise errors.ReportNotFound()

            if record.status not in (
                domain.InsightReportStatus.PUBLISHED,
                domain.InsightReportStatus.EXPIRED_AUTO_PUBLISHED,
            ):
                raise errors.ReportNotReady()

            return models.StudentReportDetailView(
                id=record.id,
                student_id=record.student_id,
                period_start_date=record.period_start_date,
                period_end_date=record.period_end_date,
                status=record.status,
                evidence_payload=record.evidence_payload,
                narrative_text=record.narrative_text,
                has_habit_telemetry=record.has_habit_telemetry,
                published_at=record.published_at,
            )

    async def get_counselor_report_detail(
        self,
        *,
        report_id: domain.InsightReportId,
        counselor_id: domain.UserId,
    ) -> models.CounselorReportDetailView:
        async with self._session_maker.begin() as session:
            record = await self._repo.get_report_by_id(session, id=report_id)
            if record is None:
                raise errors.ReportNotFound()

            is_assigned = await self._counselor_lookup.is_assigned(
                session,
                counselor_id=counselor_id,
                student_id=record.student_id,
            )
            if not is_assigned:
                raise errors.CounselorUnauthorized()

            # Mark read if first time viewing
            if record.counselor_read_at is None:
                now = datetime.now(UTC)
                await self._repo.update_counselor_read(
                    session, id=record.id, counselor_read_at=now
                )

            return models.CounselorReportDetailView(
                id=record.id,
                student_id=record.student_id,
                period_start_date=record.period_start_date,
                period_end_date=record.period_end_date,
                status=record.status,
                evidence_payload=record.evidence_payload,
                narrative_text=record.narrative_text,
                has_habit_telemetry=record.has_habit_telemetry,
                published_at=record.published_at,
                counselor_reviewed_at=record.counselor_reviewed_at,
                counselor_read_at=record.counselor_read_at,
                reviewed_by_user_id=record.reviewed_by_user_id,
            )

    async def get_student_patterns(
        self,
        *,
        student_id: domain.UserId,
    ) -> list[models.StudentPatternSummaryView]:
        async with self._session_maker() as session:
            records = await self._repo.get_patterns_for_student(
                session, student_id=student_id
            )
            return [
                models.StudentPatternSummaryView(
                    id=r.id,
                    pattern_type=r.pattern_type,
                    catalog_id=r.catalog_id,
                    status=r.status,
                    occurrences_count=r.occurrences_count,
                    consecutive_clean_count=0,
                    first_detected_at=r.first_detected_at,
                    last_detected_at=r.last_detected_at,
                    resolved_at=None,
                )
                for r in records
            ]
