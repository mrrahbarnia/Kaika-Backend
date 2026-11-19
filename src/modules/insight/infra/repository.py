from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, TypedDict
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    BlockQuestionResultModel,
    CompletedExamProjectionModel,
    DailyTelemetryModel,
    EventReceiptModel,
    InsightReportExamModel,
    InsightReportModel,
    StudentPatternModel,
    StudentPrescriptionModel,
)


def serialize_report_content(
    *,
    general_narrative: str,
    summary: domain.ReportSummaryPayload,
    sections: tuple[domain.InsightReportSection, ...],
    courses: tuple[domain.InsightCourseGroup, ...] = (),
) -> domain.ReportContentDict:
    sections_list: list[domain.ReportSectionDict] = []
    for s in sections:
        chart_dict: domain.ChartPayloadDict = {
            "chart_type": s.evidence.chart.chart_type.value,
            "student_value": s.evidence.chart.student_value,
            "recommended_value": s.evidence.chart.recommended_value,
            "unit": s.evidence.chart.unit,
            "labels": list(s.evidence.chart.labels),
            "data_points": list(s.evidence.chart.data_points),
        }
        evidence_metrics_dict: domain.EvidenceMetricsDict = {
            "student_value": s.evidence.metrics.student_value,
            "recommended_value": s.evidence.metrics.recommended_value,
            "mark_impact": s.evidence.metrics.mark_impact,
            "stability": s.evidence.metrics.stability.value,
            "triggered_exams": list(s.evidence.metrics.triggered_exams),
            "clean_exams": list(s.evidence.metrics.clean_exams),
            "diagnostic_facts": dict(s.evidence.metrics.diagnostic_facts),
        }
        evidence_dict: domain.EvidenceCardDict = {
            "chart": chart_dict,
            "metrics": evidence_metrics_dict,
            "historical_comparison": s.evidence.historical_comparison,
        }
        recommendation_dict: domain.RecommendationCardDict = {
            "prescription_type": (
                s.recommendation.prescription_type.value
                if s.recommendation.prescription_type
                else None
            ),
            "confidence_level": s.recommendation.confidence_level.value,
            "repetition_count": s.recommendation.repetition_count,
            "action_text": s.recommendation.action_text,
            "target_minutes": s.recommendation.target_minutes,
        }
        section_dict: domain.ReportSectionDict = {
            "section_id": s.section_id,
            "category": s.category.value,
            "pattern_type": s.pattern_type.value,
            "catalog_id": str(s.catalog_id),
            "headline": s.headline,
            "narrative": s.narrative,
            "evidence": evidence_dict,
            "recommendation": recommendation_dict,
        }
        sections_list.append(section_dict)

    courses_list: list[domain.ReportCourseGroupDict] = []
    sec_map: dict[str, domain.ReportSectionDict] = {
        s["section_id"]: s for s in sections_list
    }
    for cg in courses:
        cg_sections = [
            sec_map[s.section_id] for s in cg.sections if s.section_id in sec_map
        ]
        courses_list.append(
            {
                "course_id": str(cg.course_id),
                "course_name": cg.course_name,
                "score_percentage": cg.score_percentage,
                "overview_narrative": cg.overview_narrative,
                "sections": cg_sections,
            }
        )

    summary_dict: domain.ReportSummaryDict = {
        "total_superpowers": summary.total_superpowers,
        "total_bottlenecks": summary.total_bottlenecks,
        "has_habit_telemetry": summary.has_habit_telemetry,
        "total_milestones": summary.total_milestones,
        "total_masteries": summary.total_masteries,
    }

    result: domain.ReportContentDict = {
        "general_narrative": general_narrative,
        "summary": summary_dict,
        "sections": sections_list,
        "courses": courses_list,
    }
    return result


def deserialize_report_content(
    content: domain.ReportContentDict,
) -> tuple[
    str,
    domain.ReportSummaryPayload,
    tuple[domain.InsightReportSection, ...],
    tuple[domain.InsightCourseGroup, ...],
]:
    general_narrative = content.get("general_narrative", "")
    summary_data = content.get("summary", {})
    summary = domain.ReportSummaryPayload(
        total_superpowers=summary_data.get("total_superpowers", 0),
        total_bottlenecks=summary_data.get("total_bottlenecks", 0),
        has_habit_telemetry=summary_data.get("has_habit_telemetry", False),
        total_milestones=summary_data.get("total_milestones", 0),
        total_masteries=summary_data.get("total_masteries", 0),
    )
    sections_list: list[domain.InsightReportSection] = []
    for s in content.get("sections", []):
        ev_data = s["evidence"]
        ch_data = ev_data["chart"]
        rec_val = ch_data.get("recommended_value")
        recommended_value: float | None = (
            float(rec_val) if rec_val is not None else None
        )
        chart = domain.ChartPayload(
            chart_type=domain.ChartType(ch_data["chart_type"]),
            student_value=float(ch_data["student_value"]),
            recommended_value=recommended_value,
            unit=str(ch_data.get("unit", "PERCENT")),
            labels=tuple(ch_data.get("labels", ())),
            data_points=tuple(ch_data.get("data_points", ())),
        )
        m_data = ev_data.get("metrics", {})
        diag_facts: domain.DiagnosticFactsDict = dict(
            m_data.get("diagnostic_facts", {})
        )

        evidence_metrics = domain.EvidenceMetrics(
            student_value=float(m_data.get("student_value", 0.0)),
            recommended_value=float(m_data.get("recommended_value", 0.0)),
            mark_impact=float(m_data.get("mark_impact", 0.0)),
            stability=domain.PatternStability(
                str(m_data.get("stability", domain.PatternStability.ISOLATED.value))
            ),
            triggered_exams=tuple(str(x) for x in m_data.get("triggered_exams", [])),
            clean_exams=tuple(str(x) for x in m_data.get("clean_exams", [])),
            diagnostic_facts=diag_facts,
        )
        evidence = domain.EvidenceCard(
            chart=chart,
            metrics=evidence_metrics,
            historical_comparison=ev_data.get("historical_comparison"),
        )
        rec_data = s["recommendation"]
        presc_val = rec_data.get("prescription_type")
        prescription_type: domain.PrescriptionType | None = (
            domain.PrescriptionType(presc_val) if presc_val is not None else None
        )
        recommendation = domain.RecommendationCard(
            prescription_type=prescription_type,
            confidence_level=domain.ConfidenceLevel(rec_data["confidence_level"]),
            repetition_count=int(rec_data.get("repetition_count", 0)),
            action_text=str(rec_data.get("action_text", "")),
            target_minutes=int(rec_data.get("target_minutes", 0)),
        )
        section = domain.InsightReportSection(
            section_id=str(s["section_id"]),
            category=domain.InsightCategory(s["category"]),
            pattern_type=domain.PatternType(s["pattern_type"]),
            catalog_id=domain.CatalogId(UUID(str(s["catalog_id"]))),
            headline=str(s["headline"]),
            narrative=str(s["narrative"]),
            evidence=evidence,
            recommendation=recommendation,
        )
        sections_list.append(section)

    sections_by_id = {sec.section_id: sec for sec in sections_list}
    courses_list: list[domain.InsightCourseGroup] = []
    for cg_data in content.get("courses", []):
        child_sections = tuple(
            sections_by_id[s_data["section_id"]]
            for s_data in cg_data.get("sections", [])
            if s_data.get("section_id") in sections_by_id
        )
        courses_list.append(
            domain.InsightCourseGroup(
                course_id=domain.CatalogId(UUID(str(cg_data["course_id"]))),
                course_name=str(cg_data.get("course_name", "")),
                score_percentage=cg_data.get("score_percentage"),
                overview_narrative=str(cg_data.get("overview_narrative", "")),
                sections=child_sections,
            )
        )

    return (
        general_narrative,
        summary,
        tuple(sections_list),
        tuple(courses_list),
    )


@dataclass(frozen=True, kw_only=True)
class InsightReportRecord:
    id: domain.InsightReportId
    student_id: domain.UserId
    period_start_date: date
    period_end_date: date
    status: domain.InsightReportStatus
    report_content: domain.ReportContentDict
    has_habit_telemetry: bool
    reviewed_by_user_id: domain.UserId | None
    counselor_reviewed_at: datetime | None
    counselor_read_at: datetime | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime
    exam_analysis_ids: tuple[domain.ExamAnalysisId, ...]


@dataclass(frozen=True, kw_only=True)
class InsightReportSummaryRecord:
    id: domain.InsightReportId
    student_id: domain.UserId
    period_start_date: date
    period_end_date: date
    status: domain.InsightReportStatus
    has_habit_telemetry: bool
    published_at: datetime | None
    counselor_read_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class StudentPatternRecord:
    id: domain.PatternTrackerId
    student_id: domain.UserId
    pattern_type: domain.PatternType
    catalog_id: domain.CatalogId
    status: domain.PatternStatus
    occurrences_count: int
    consecutive_clean_count: int
    first_detected_at: datetime
    last_detected_at: datetime
    resolved_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class StudentPrescriptionRecord:
    id: domain.PrescriptionId
    student_id: domain.UserId
    pattern_id: domain.PatternTrackerId
    report_id: domain.InsightReportId
    prescription_type: domain.PrescriptionType
    target_minutes: int
    current_completed_minutes: int
    compliance_status: domain.ComplianceStatus
    outcome_status: domain.OutcomeStatus
    prescribed_at: datetime
    evaluated_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class DailyTelemetryRecord:
    id: domain.DailyTelemetryId
    student_id: domain.UserId
    date: date
    catalog_id: domain.CatalogId | None
    planned_minutes: int
    actual_minutes: int
    unplanned_minutes: int
    study_minutes: int
    review_minutes: int
    video_minutes: int
    timed_question_minutes: int
    practice_question_minutes: int
    educational_question_minutes: int
    exam_question_minutes: int
    review_question_minutes: int
    question_blocks_executed_count: int


@dataclass(frozen=True, kw_only=True)
class BlockQuestionResultRecord:
    block_id: UUID
    student_id: domain.UserId
    date: date
    catalog_id: domain.CatalogId
    question_mode: domain.TelemetryQuestionMode
    attempted_count: int
    correct_count: int
    wrong_count: int
    unanswered_count: int


@dataclass(frozen=True, kw_only=True)
class CompletedExamRecord:
    exam_analysis_id: domain.ExamAnalysisId
    student_id: domain.UserId
    exam_title: str
    exam_date: date
    subjects: list[domain.CompletedExamSubjectDict]
    created_at: datetime


class CatalogBlockReportStatsDict(TypedDict):
    reported_blocks: int
    educational_attempted: int
    educational_correct: int
    relevant_attempted: int
    relevant_correct: int
    total_attempted: int
    total_correct: int


def _map_to_domain_prescription(
    model: StudentPrescriptionModel,
    catalog_id: domain.CatalogId,
) -> domain.StudentPrescription:
    return domain.StudentPrescription(
        id=model.id,
        student_id=model.student_id,
        pattern_id=model.pattern_id,
        report_id=model.report_id,
        prescription_type=model.prescription_type,
        target_catalog_id=catalog_id,
        target_minutes=model.target_minutes,
        current_completed_minutes=model.current_completed_minutes,
        compliance_status=model.compliance_status,
        outcome_status=model.outcome_status,
        created_at=model.prescribed_at,
        updated_at=model.prescribed_at,
        evaluated_at=model.evaluated_at,
    )


def _map_to_domain_pattern(
    model: StudentPatternModel,
) -> domain.StudentPattern:
    return domain.StudentPattern(
        id=model.id,
        student_id=model.student_id,
        pattern_type=model.pattern_type,
        catalog_id=model.catalog_id,
        status=model.status,
        occurrences_count=model.occurrences_count,
        consecutive_clean_count=model.consecutive_clean_count,
        first_detected_at=model.first_detected_at,
        last_detected_at=model.last_detected_at,
        resolved_at=model.resolved_at,
    )


class PostgresInsightRepository:
    async def record_receipt(
        self,
        session: AsyncSession,
        *,
        event_id: UUID,
        handler_name: str,
    ) -> bool:
        stmt = (
            pg_insert(EventReceiptModel)
            .values(
                {
                    EventReceiptModel.event_id: event_id,
                    EventReceiptModel.handler_name: handler_name,
                }
            )
            .on_conflict_do_nothing(
                index_elements=[
                    EventReceiptModel.event_id,
                    EventReceiptModel.handler_name,
                ]
            )
            .returning(EventReceiptModel.event_id)
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def add_report(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
        student_id: domain.UserId,
        period_start_date: date,
        period_end_date: date,
        status: domain.InsightReportStatus,
        report_content: domain.ReportContentDict,
        has_habit_telemetry: bool,
        exam_analysis_ids: tuple[domain.ExamAnalysisId, ...],
        reviewed_by_user_id: domain.UserId | None = None,
        counselor_reviewed_at: datetime | None = None,
        published_at: datetime | None = None,
    ) -> None:
        report_stmt = pg_insert(InsightReportModel).values(
            {
                InsightReportModel.id: id,
                InsightReportModel.student_id: student_id,
                InsightReportModel.period_start_date: period_start_date,
                InsightReportModel.period_end_date: period_end_date,
                InsightReportModel.status: status,
                InsightReportModel.report_content: report_content,
                InsightReportModel.has_habit_telemetry: has_habit_telemetry,
                InsightReportModel.reviewed_by_user_id: reviewed_by_user_id,
                InsightReportModel.counselor_reviewed_at: counselor_reviewed_at,
                InsightReportModel.published_at: published_at,
            }
        )
        await session.execute(report_stmt)

        if exam_analysis_ids:
            exam_rows: list[dict[Any, Any]] = [
                {
                    InsightReportExamModel.report_id: id,
                    InsightReportExamModel.exam_analysis_id: exam_id,
                }
                for exam_id in exam_analysis_ids
            ]
            exams_stmt = pg_insert(InsightReportExamModel).values(exam_rows)
            await session.execute(exams_stmt)

    async def update_report_status(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
        status: domain.InsightReportStatus,
        reviewed_by_user_id: domain.UserId | None = None,
        counselor_reviewed_at: datetime | None = None,
        published_at: datetime | None = None,
    ) -> None:
        values_dict: dict[Any, Any] = {InsightReportModel.status: status}
        if reviewed_by_user_id is not None:
            values_dict[InsightReportModel.reviewed_by_user_id] = reviewed_by_user_id
        if counselor_reviewed_at is not None:
            values_dict[InsightReportModel.counselor_reviewed_at] = (
                counselor_reviewed_at
            )
        if published_at is not None:
            values_dict[InsightReportModel.published_at] = published_at

        stmt = (
            sa.update(InsightReportModel)
            .where(InsightReportModel.id == id)
            .values(values_dict)
        )
        await session.execute(stmt)

    async def update_counselor_read(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
        counselor_read_at: datetime,
    ) -> None:
        stmt = (
            sa.update(InsightReportModel)
            .where(
                InsightReportModel.id == id,
                InsightReportModel.counselor_read_at.is_(None),
            )
            .values({InsightReportModel.counselor_read_at: counselor_read_at})
        )
        await session.execute(stmt)

    async def _hydrate_report(
        self,
        session: AsyncSession,
        model: InsightReportModel,
    ) -> domain.InsightReport:
        exams_stmt = (
            sa.select(InsightReportExamModel.exam_analysis_id)
            .where(InsightReportExamModel.report_id == model.id)
            .order_by(InsightReportExamModel.created_at.asc())
        )
        exams_result = await session.execute(exams_stmt)
        exam_ids: tuple[domain.ExamAnalysisId, ...] = tuple(
            exams_result.scalars().all()
        )
        general_narrative, summary, sections, courses = deserialize_report_content(
            model.report_content
        )
        return domain.InsightReport(
            id=model.id,
            student_id=model.student_id,
            period_start_date=model.period_start_date,
            period_end_date=model.period_end_date,
            exam_analysis_ids=exam_ids,
            status=model.status,
            general_narrative=general_narrative,
            summary=summary,
            sections=sections,
            courses=courses,
            has_habit_telemetry=model.has_habit_telemetry,
            reviewed_by_user_id=model.reviewed_by_user_id,
            counselor_reviewed_at=model.counselor_reviewed_at,
            counselor_read_at=model.counselor_read_at,
            published_at=model.published_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
        )

    async def get_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
    ) -> domain.InsightReport | None:
        stmt = sa.select(InsightReportModel).where(InsightReportModel.id == id)
        result = await session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        return await self._hydrate_report(session, model)

    async def get_report_record_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
    ) -> InsightReportRecord | None:
        stmt = sa.select(InsightReportModel).where(InsightReportModel.id == id)
        result = await session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        exams_stmt = (
            sa.select(InsightReportExamModel.exam_analysis_id)
            .where(InsightReportExamModel.report_id == model.id)
            .order_by(InsightReportExamModel.created_at.asc())
        )
        exams_result = await session.execute(exams_stmt)
        exam_ids: tuple[domain.ExamAnalysisId, ...] = tuple(
            exams_result.scalars().all()
        )

        return InsightReportRecord(
            id=model.id,
            student_id=model.student_id,
            period_start_date=model.period_start_date,
            period_end_date=model.period_end_date,
            status=model.status,
            report_content=model.report_content,
            has_habit_telemetry=model.has_habit_telemetry,
            reviewed_by_user_id=model.reviewed_by_user_id,
            counselor_reviewed_at=model.counselor_reviewed_at,
            counselor_read_at=model.counselor_read_at,
            published_at=model.published_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
            exam_analysis_ids=exam_ids,
        )

    async def get_report_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
    ) -> InsightReportRecord | None:
        return await self.get_report_record_by_id(session, id=id)

    async def get_report_by_period(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        period_start_date: date,
        period_end_date: date,
    ) -> InsightReportRecord | None:
        stmt = sa.select(InsightReportModel).where(
            InsightReportModel.student_id == student_id,
            InsightReportModel.period_start_date == period_start_date,
            InsightReportModel.period_end_date == period_end_date,
        )
        result = await session.execute(stmt)
        model = result.scalar_one_or_none()
        if model is None:
            return None

        exams_stmt = (
            sa.select(InsightReportExamModel.exam_analysis_id)
            .where(InsightReportExamModel.report_id == model.id)
            .order_by(InsightReportExamModel.created_at.asc())
        )
        exams_result = await session.execute(exams_stmt)
        exam_ids: tuple[domain.ExamAnalysisId, ...] = tuple(
            exams_result.scalars().all()
        )

        return InsightReportRecord(
            id=model.id,
            student_id=model.student_id,
            period_start_date=model.period_start_date,
            period_end_date=model.period_end_date,
            status=model.status,
            report_content=model.report_content,
            has_habit_telemetry=model.has_habit_telemetry,
            reviewed_by_user_id=model.reviewed_by_user_id,
            counselor_reviewed_at=model.counselor_reviewed_at,
            counselor_read_at=model.counselor_read_at,
            published_at=model.published_at,
            created_at=model.created_at,
            updated_at=model.updated_at,
            exam_analysis_ids=exam_ids,
        )

    async def list_reports_by_student(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        limit: int = 20,
        before_date: date | None = None,
        before_id: domain.InsightReportId | None = None,
    ) -> list[InsightReportSummaryRecord]:
        query = (
            sa.select(
                InsightReportModel.id,
                InsightReportModel.student_id,
                InsightReportModel.period_start_date,
                InsightReportModel.period_end_date,
                InsightReportModel.status,
                InsightReportModel.has_habit_telemetry,
                InsightReportModel.published_at,
                InsightReportModel.counselor_read_at,
            )
            .where(InsightReportModel.student_id == student_id)
            .order_by(
                InsightReportModel.period_start_date.desc(),
                InsightReportModel.id.desc(),
            )
            .limit(limit)
        )

        if before_date is not None and before_id is not None:
            query = query.where(
                sa.tuple_(InsightReportModel.period_start_date, InsightReportModel.id)
                < (before_date, before_id)
            )

        result = await session.execute(query)
        rows = result.tuples().all()
        return [
            InsightReportSummaryRecord(
                id=row[0],
                student_id=row[1],
                period_start_date=row[2],
                period_end_date=row[3],
                status=row[4],
                has_habit_telemetry=row[5],
                published_at=row[6],
                counselor_read_at=row[7],
            )
            for row in rows
        ]

    async def list_reports_for_counselor(
        self,
        session: AsyncSession,
        *,
        student_ids: list[domain.UserId],
        status: domain.InsightReportStatus | None = None,
        unread_only: bool = False,
        limit: int = 30,
        before_date: date | None = None,
        before_id: domain.InsightReportId | None = None,
    ) -> list[InsightReportSummaryRecord]:
        if not student_ids:
            return []

        query = (
            sa.select(
                InsightReportModel.id,
                InsightReportModel.student_id,
                InsightReportModel.period_start_date,
                InsightReportModel.period_end_date,
                InsightReportModel.status,
                InsightReportModel.has_habit_telemetry,
                InsightReportModel.published_at,
                InsightReportModel.counselor_read_at,
            )
            .where(InsightReportModel.student_id.in_(student_ids))
            .order_by(
                InsightReportModel.period_start_date.desc(),
                InsightReportModel.id.desc(),
            )
            .limit(limit)
        )

        if status is not None:
            query = query.where(InsightReportModel.status == status)
        if unread_only:
            query = query.where(InsightReportModel.counselor_read_at.is_(None))

        if before_date is not None and before_id is not None:
            query = query.where(
                sa.tuple_(InsightReportModel.period_start_date, InsightReportModel.id)
                < (before_date, before_id)
            )

        result = await session.execute(query)
        rows = result.tuples().all()
        return [
            InsightReportSummaryRecord(
                id=row[0],
                student_id=row[1],
                period_start_date=row[2],
                period_end_date=row[3],
                status=row[4],
                has_habit_telemetry=row[5],
                published_at=row[6],
                counselor_read_at=row[7],
            )
            for row in rows
        ]

    async def get_expired_pending_reports(
        self,
        session: AsyncSession,
        *,
        expired_before: datetime,
        limit: int = 50,
    ) -> list[domain.InsightReportId]:
        stmt = (
            sa.select(InsightReportModel.id)
            .where(
                InsightReportModel.status
                == domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
                InsightReportModel.created_at <= expired_before,
            )
            .order_by(InsightReportModel.created_at.asc())
            .limit(limit)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def claim_pending_generating_reports(
        self,
        session: AsyncSession,
        *,
        batch_size: int,
        now: datetime,
        stale_before: datetime,
        db_lock: DBLock | None = None,
    ) -> list[domain.InsightReportId]:
        """
        [SELECT set_config('lock_timeout', :timeout, true);]

        UPDATE insight_reports
        SET status = 'SYNTHESIZING',
            updated_at = :now
        WHERE insight_reports.id IN (
            SELECT insight_reports.id
            FROM insight_reports
            WHERE (insight_reports.status = 'GENERATING')
               OR (insight_reports.status = 'SYNTHESIZING' AND insight_reports.updated_at <= :stale_before)
            ORDER BY insight_reports.created_at ASC, insight_reports.id ASC
            LIMIT :batch_size
            FOR UPDATE SKIP LOCKED
        )
        RETURNING insight_reports.id;
        """
        lock = db_lock or DBLock(is_active=True, timeout_second=2, skip_locked=True)
        if lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{lock.timeout_second}s",
                        True,
                    )
                )
            )

        ready = InsightReportModel.status == domain.InsightReportStatus.GENERATING
        stale = sa.and_(
            InsightReportModel.status == domain.InsightReportStatus.SYNTHESIZING,
            InsightReportModel.updated_at <= stale_before,
        )
        claimable_subquery = (
            sa.select(InsightReportModel.id)
            .where(sa.or_(ready, stale))
            .order_by(
                InsightReportModel.created_at.asc(),
                InsightReportModel.id.asc(),
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        stmt = (
            sa.update(InsightReportModel)
            .where(InsightReportModel.id.in_(claimable_subquery))
            .values(
                {
                    InsightReportModel.status: domain.InsightReportStatus.SYNTHESIZING,
                    InsightReportModel.updated_at: now,
                }
            )
            .returning(InsightReportModel.id)
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def upsert_pattern(
        self,
        session: AsyncSession,
        *,
        id: domain.PatternTrackerId,
        student_id: domain.UserId,
        pattern_type: domain.PatternType,
        catalog_id: domain.CatalogId,
        status: domain.PatternStatus,
        detected_at: datetime,
    ) -> None:
        insert_dict: dict[Any, Any] = {
            StudentPatternModel.id: id,
            StudentPatternModel.student_id: student_id,
            StudentPatternModel.pattern_type: pattern_type,
            StudentPatternModel.catalog_id: catalog_id,
            StudentPatternModel.status: status,
            StudentPatternModel.occurrences_count: 1,
            StudentPatternModel.consecutive_clean_count: 0,
            StudentPatternModel.first_detected_at: detected_at,
            StudentPatternModel.last_detected_at: detected_at,
            StudentPatternModel.resolved_at: None,
        }
        stmt = (
            pg_insert(StudentPatternModel)
            .values(insert_dict)
            .on_conflict_do_update(
                constraint="uq_insight_student_patterns_key",
                set_={
                    StudentPatternModel.occurrences_count: (
                        StudentPatternModel.occurrences_count + 1
                    ),
                    StudentPatternModel.consecutive_clean_count: 0,
                    StudentPatternModel.status: status,
                    StudentPatternModel.last_detected_at: detected_at,
                    StudentPatternModel.resolved_at: None,
                },
            )
        )
        await session.execute(stmt)

    async def get_patterns_for_student(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
    ) -> list[StudentPatternRecord]:
        stmt = sa.select(StudentPatternModel).where(
            StudentPatternModel.student_id == student_id
        )
        result = await session.execute(stmt)
        models = result.scalars().all()
        return [
            StudentPatternRecord(
                id=m.id,
                student_id=m.student_id,
                pattern_type=m.pattern_type,
                catalog_id=m.catalog_id,
                status=m.status,
                occurrences_count=m.occurrences_count,
                consecutive_clean_count=m.consecutive_clean_count,
                first_detected_at=m.first_detected_at,
                last_detected_at=m.last_detected_at,
                resolved_at=m.resolved_at,
            )
            for m in models
        ]

    async def add_prescription(
        self,
        session: AsyncSession,
        *,
        id: domain.PrescriptionId,
        student_id: domain.UserId,
        pattern_id: domain.PatternTrackerId,
        report_id: domain.InsightReportId,
        prescription_type: domain.PrescriptionType,
        target_minutes: int,
    ) -> None:
        stmt = pg_insert(StudentPrescriptionModel).values(
            {
                StudentPrescriptionModel.id: id,
                StudentPrescriptionModel.student_id: student_id,
                StudentPrescriptionModel.pattern_id: pattern_id,
                StudentPrescriptionModel.report_id: report_id,
                StudentPrescriptionModel.prescription_type: prescription_type,
                StudentPrescriptionModel.target_minutes: target_minutes,
                StudentPrescriptionModel.current_completed_minutes: 0,
                StudentPrescriptionModel.compliance_status: domain.ComplianceStatus.PENDING,
                StudentPrescriptionModel.outcome_status: domain.OutcomeStatus.PENDING,
            }
        )
        await session.execute(stmt)

    async def get_habit_ledger(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
    ) -> domain.StudentHabitLedger:
        stmt = (
            sa.select(StudentPatternModel, sa.Nullable(StudentPrescriptionModel))
            .select_from(StudentPatternModel)
            .outerjoin(
                StudentPrescriptionModel,
                sa.and_(
                    StudentPrescriptionModel.pattern_id == StudentPatternModel.id,
                    StudentPrescriptionModel.student_id == student_id,
                    sa.or_(
                        StudentPrescriptionModel.compliance_status
                        == domain.ComplianceStatus.PENDING,
                        StudentPrescriptionModel.outcome_status
                        == domain.OutcomeStatus.PENDING,
                    ),
                ),
            )
            .where(StudentPatternModel.student_id == student_id)
        )
        result = await session.execute(stmt)
        rows = result.tuples().all()

        patterns_dict: dict[
            tuple[domain.PatternType, domain.CatalogId], domain.StudentPattern
        ] = {}
        prescriptions_list: list[domain.StudentPrescription] = []
        seen_prescription_ids: set[domain.PrescriptionId] = set()

        for pattern_model, presc_model in rows:
            pat_key = (pattern_model.pattern_type, pattern_model.catalog_id)
            if pat_key not in patterns_dict:
                patterns_dict[pat_key] = _map_to_domain_pattern(pattern_model)

            if (presc_model is not None) and (
                presc_model.id not in seen_prescription_ids
            ):
                seen_prescription_ids.add(presc_model.id)
                prescriptions_list.append(
                    _map_to_domain_prescription(presc_model, pattern_model.catalog_id)
                )

        return domain.StudentHabitLedger(
            id=domain.StudentHabitLedgerId(uuid7()),
            student_id=student_id,
            patterns=patterns_dict,
            prescriptions=prescriptions_list,
        )

    async def save_habit_ledger(
        self,
        session: AsyncSession,
        *,
        ledger: domain.StudentHabitLedger,
    ) -> None:
        for p in ledger.patterns.values():
            pat_stmt = (
                pg_insert(StudentPatternModel)
                .values(
                    {
                        StudentPatternModel.id: p.id,
                        StudentPatternModel.student_id: p.student_id,
                        StudentPatternModel.pattern_type: p.pattern_type,
                        StudentPatternModel.catalog_id: p.catalog_id,
                        StudentPatternModel.status: p.status,
                        StudentPatternModel.occurrences_count: p.occurrences_count,
                        StudentPatternModel.consecutive_clean_count: p.consecutive_clean_count,
                        StudentPatternModel.first_detected_at: p.first_detected_at,
                        StudentPatternModel.last_detected_at: p.last_detected_at,
                        StudentPatternModel.resolved_at: p.resolved_at,
                    }
                )
                .on_conflict_do_update(
                    constraint="uq_insight_student_patterns_key",
                    set_={
                        StudentPatternModel.occurrences_count: p.occurrences_count,
                        StudentPatternModel.consecutive_clean_count: p.consecutive_clean_count,
                        StudentPatternModel.status: p.status,
                        StudentPatternModel.last_detected_at: p.last_detected_at,
                        StudentPatternModel.resolved_at: p.resolved_at,
                    },
                )
            )
            await session.execute(pat_stmt)

        for pr in ledger.prescriptions:
            presc_stmt = (
                pg_insert(StudentPrescriptionModel)
                .values(
                    {
                        StudentPrescriptionModel.id: pr.id,
                        StudentPrescriptionModel.student_id: pr.student_id,
                        StudentPrescriptionModel.pattern_id: pr.pattern_id,
                        StudentPrescriptionModel.report_id: pr.report_id,
                        StudentPrescriptionModel.prescription_type: pr.prescription_type,
                        StudentPrescriptionModel.target_minutes: pr.target_minutes,
                        StudentPrescriptionModel.current_completed_minutes: pr.current_completed_minutes,
                        StudentPrescriptionModel.compliance_status: pr.compliance_status,
                        StudentPrescriptionModel.outcome_status: pr.outcome_status,
                        StudentPrescriptionModel.prescribed_at: pr.created_at,
                        StudentPrescriptionModel.evaluated_at: pr.evaluated_at,
                    }
                )
                .on_conflict_do_update(
                    index_elements=[StudentPrescriptionModel.id],
                    set_={
                        StudentPrescriptionModel.current_completed_minutes: pr.current_completed_minutes,
                        StudentPrescriptionModel.compliance_status: pr.compliance_status,
                        StudentPrescriptionModel.outcome_status: pr.outcome_status,
                        StudentPrescriptionModel.evaluated_at: pr.evaluated_at,
                    },
                )
            )
            await session.execute(presc_stmt)

    async def get_pre_exam_review_minutes_by_date_map(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        catalog_ids: Sequence[domain.CatalogId],
        exam_dates: Sequence[date],
        window_days: int,
    ) -> dict[date, dict[domain.CatalogId, int]]:
        if not catalog_ids or not exam_dates:
            empty_by_date: dict[date, dict[domain.CatalogId, int]] = {}
            return empty_by_date

        unique_exam_dates = sorted(set(exam_dates))
        min_date = min(unique_exam_dates) - timedelta(days=window_days)
        max_date = max(unique_exam_dates)

        # Single lightweight query reading daily review minutes across the bounding date range
        stmt = sa.select(
            DailyTelemetryModel.catalog_id,
            DailyTelemetryModel.date,
            sa.func.coalesce(
                DailyTelemetryModel.review_minutes
                + DailyTelemetryModel.review_question_minutes,
                0,
            ),
        ).where(
            DailyTelemetryModel.student_id == student_id,
            DailyTelemetryModel.catalog_id.in_(catalog_ids),
            DailyTelemetryModel.date >= min_date,
            DailyTelemetryModel.date <= max_date,
        )
        rows = (await session.execute(stmt)).tuples().all()

        daily_by_cat: dict[domain.CatalogId, dict[date, int]] = {}
        for cat_id, d, mins in rows:
            if cat_id is not None:
                daily_by_cat.setdefault(cat_id, {})[d] = int(mins or 0)

        result: dict[date, dict[domain.CatalogId, int]] = {}
        for ed in unique_exam_dates:
            window_dates = [
                ed - timedelta(days=offset) for offset in range(window_days + 1)
            ]
            date_map: dict[domain.CatalogId, int] = {}
            for cat_id in catalog_ids:
                cat_daily = daily_by_cat.get(cat_id, {})
                tot = sum(cat_daily.get(d, 0) for d in window_dates)
                date_map[cat_id] = tot
            result[ed] = date_map

        return result

    async def get_deduplicated_pre_exam_review_minutes_map(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        catalog_ids: Sequence[domain.CatalogId],
        exam_dates: Sequence[date],
        window_days: int,
    ) -> dict[domain.CatalogId, int]:
        if not catalog_ids or not exam_dates:
            empty_map: dict[domain.CatalogId, int] = {}
            return empty_map

        unique_dates: set[date] = set()
        for ed in exam_dates:
            for offset in range(window_days + 1):
                unique_dates.add(ed - timedelta(days=offset))

        stmt = (
            sa.select(
                DailyTelemetryModel.catalog_id,
                sa.func.coalesce(
                    sa.func.sum(
                        DailyTelemetryModel.review_minutes
                        + DailyTelemetryModel.review_question_minutes
                    ),
                    0,
                ),
            )
            .where(
                DailyTelemetryModel.student_id == student_id,
                DailyTelemetryModel.catalog_id.in_(catalog_ids),
                DailyTelemetryModel.date.in_(unique_dates),
            )
            .group_by(DailyTelemetryModel.catalog_id)
        )
        rows = (await session.execute(stmt)).tuples().all()
        result_map: dict[domain.CatalogId, int] = {
            cat_id: mins for cat_id, mins in rows if cat_id is not None
        }

        return result_map

    async def get_preceding_period_completed_exams(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        period_start_date: date,
        # TODO - Recieve this from application layer later. because this is a business rule that should be configurable.
        window_days: int = 14,
    ) -> list[CompletedExamRecord]:
        start_date = period_start_date - timedelta(days=window_days)
        stmt = (
            sa.select(CompletedExamProjectionModel)
            .where(
                CompletedExamProjectionModel.student_id == student_id,
                CompletedExamProjectionModel.exam_date >= start_date,
                CompletedExamProjectionModel.exam_date < period_start_date,
            )
            .order_by(CompletedExamProjectionModel.exam_date.asc())
        )
        models = (await session.execute(stmt)).scalars().all()
        if models:
            return [
                CompletedExamRecord(
                    exam_analysis_id=m.exam_analysis_id,
                    student_id=m.student_id,
                    exam_title=m.exam_title,
                    exam_date=m.exam_date,
                    subjects=list(m.subjects or []),
                    created_at=m.created_at,
                )
                for m in models
            ]

        # Fallback: look back to the latest completed exam date before period_start_date
        max_date_stmt = sa.select(
            sa.func.max(CompletedExamProjectionModel.exam_date)
        ).where(
            CompletedExamProjectionModel.student_id == student_id,
            CompletedExamProjectionModel.exam_date < period_start_date,
        )
        latest_date = await session.scalar(max_date_stmt)
        if latest_date is None:
            empty_list: list[CompletedExamRecord] = []
            return empty_list

        fallback_start = latest_date - timedelta(days=window_days)
        fallback_stmt = (
            sa.select(CompletedExamProjectionModel)
            .where(
                CompletedExamProjectionModel.student_id == student_id,
                CompletedExamProjectionModel.exam_date >= fallback_start,
                CompletedExamProjectionModel.exam_date <= latest_date,
            )
            .order_by(CompletedExamProjectionModel.exam_date.asc())
        )
        fallback_models = (await session.execute(fallback_stmt)).scalars().all()
        return [
            CompletedExamRecord(
                exam_analysis_id=m.exam_analysis_id,
                student_id=m.student_id,
                exam_title=m.exam_title,
                exam_date=m.exam_date,
                subjects=list(m.subjects or []),
                created_at=m.created_at,
            )
            for m in fallback_models
        ]

    async def get_active_prescriptions(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
    ) -> list[StudentPrescriptionRecord]:
        stmt = (
            sa.select(StudentPrescriptionModel)
            .select_from(StudentPrescriptionModel)
            .join(
                StudentPatternModel,
                StudentPrescriptionModel.pattern_id == StudentPatternModel.id,
            )
            .join(
                InsightReportModel,
                StudentPrescriptionModel.report_id == InsightReportModel.id,
            )
            .where(
                StudentPrescriptionModel.student_id == student_id,
                StudentPrescriptionModel.compliance_status
                == domain.ComplianceStatus.PENDING,
                StudentPatternModel.status != domain.PatternStatus.RESOLVED,
                InsightReportModel.status != domain.InsightReportStatus.REJECTED,
            )
        )
        result = await session.execute(stmt)
        models = result.scalars().all()

        return [
            StudentPrescriptionRecord(
                id=m.id,
                student_id=m.student_id,
                pattern_id=m.pattern_id,
                report_id=m.report_id,
                prescription_type=m.prescription_type,
                target_minutes=m.target_minutes,
                current_completed_minutes=m.current_completed_minutes,
                compliance_status=m.compliance_status,
                outcome_status=m.outcome_status,
                prescribed_at=m.prescribed_at,
                evaluated_at=m.evaluated_at,
            )
            for m in models
        ]

    async def get_prescription_by_id(
        self,
        session: AsyncSession,
        *,
        prescription_id: domain.PrescriptionId,
    ) -> StudentPrescriptionRecord | None:
        stmt = sa.select(StudentPrescriptionModel).where(
            StudentPrescriptionModel.id == prescription_id
        )
        result = await session.execute(stmt)
        m = result.scalar_one_or_none()
        if m is None:
            return None
        return StudentPrescriptionRecord(
            id=m.id,
            student_id=m.student_id,
            pattern_id=m.pattern_id,
            report_id=m.report_id,
            prescription_type=m.prescription_type,
            target_minutes=m.target_minutes,
            current_completed_minutes=m.current_completed_minutes,
            compliance_status=m.compliance_status,
            outcome_status=m.outcome_status,
            prescribed_at=m.prescribed_at,
            evaluated_at=m.evaluated_at,
        )

    async def get_prescriptions_for_student(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
    ) -> list[StudentPrescriptionRecord]:
        stmt = sa.select(StudentPrescriptionModel).where(
            StudentPrescriptionModel.student_id == student_id
        )
        result = await session.execute(stmt)
        models = result.scalars().all()
        return [
            StudentPrescriptionRecord(
                id=m.id,
                student_id=m.student_id,
                pattern_id=m.pattern_id,
                report_id=m.report_id,
                prescription_type=m.prescription_type,
                target_minutes=m.target_minutes,
                current_completed_minutes=m.current_completed_minutes,
                compliance_status=m.compliance_status,
                outcome_status=m.outcome_status,
                prescribed_at=m.prescribed_at,
                evaluated_at=m.evaluated_at,
            )
            for m in models
        ]

    async def supersede_prescriptions_for_pattern(
        self,
        session: AsyncSession,
        *,
        pattern_id: domain.PatternTrackerId,
        at: datetime,
    ) -> None:
        stmt = sa.select(StudentPatternModel.student_id).where(
            StudentPatternModel.id == pattern_id
        )
        student_id = await session.scalar(stmt)
        if student_id is None:
            return
        ledger = await self.get_habit_ledger(session, student_id=student_id)
        ledger.supersede_pending_prescriptions_for_pattern(pattern_id, at)
        await self.save_habit_ledger(session, ledger=ledger)

    async def cancel_prescriptions_for_report(
        self,
        session: AsyncSession,
        *,
        report_id: domain.InsightReportId,
        at: datetime,
    ) -> None:
        stmt = (
            sa.update(StudentPrescriptionModel)
            .where(
                StudentPrescriptionModel.report_id == report_id,
                StudentPrescriptionModel.compliance_status
                == domain.ComplianceStatus.PENDING,
            )
            .values(
                {
                    StudentPrescriptionModel.compliance_status: domain.ComplianceStatus.IGNORED,
                    StudentPrescriptionModel.evaluated_at: at,
                }
            )
        )
        await session.execute(stmt)

    async def update_pattern_status(
        self,
        session: AsyncSession,
        *,
        pattern_id: domain.PatternTrackerId,
        status: domain.PatternStatus,
    ) -> None:
        stmt = (
            sa.update(StudentPatternModel)
            .where(StudentPatternModel.id == pattern_id)
            .values({StudentPatternModel.status: status})
        )
        await session.execute(stmt)

    async def get_latest_completed_exam(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        exclude_exam_id: domain.ExamAnalysisId,
    ) -> CompletedExamRecord | None:
        stmt = (
            sa.select(CompletedExamProjectionModel)
            .where(
                CompletedExamProjectionModel.student_id == student_id,
                CompletedExamProjectionModel.exam_analysis_id != exclude_exam_id,
            )
            .order_by(
                sa.text("exam_date DESC"),
                sa.text("exam_analysis_id DESC"),
            )
            .limit(1)
        )
        m = await session.scalar(stmt)
        if m is None:
            return None

        return CompletedExamRecord(
            exam_analysis_id=m.exam_analysis_id,
            student_id=m.student_id,
            exam_title=m.exam_title,
            exam_date=m.exam_date,
            subjects=list(m.subjects or []),
            created_at=m.created_at,
        )

    async def upsert_daily_telemetry(
        self,
        session: AsyncSession,
        *,
        id: domain.DailyTelemetryId,
        student_id: domain.UserId,
        date: date,
        catalog_id: domain.CatalogId | None,
        planned_minutes: int = 0,
        actual_minutes: int = 0,
        unplanned_minutes: int = 0,
        study_minutes: int = 0,
        review_minutes: int = 0,
        video_minutes: int = 0,
        timed_question_minutes: int = 0,
        practice_question_minutes: int = 0,
        educational_question_minutes: int = 0,
        exam_question_minutes: int = 0,
        review_question_minutes: int = 0,
        question_blocks_executed_count: int = 0,
    ) -> None:
        insert_dict: dict[Any, Any] = {
            DailyTelemetryModel.id: id,
            DailyTelemetryModel.student_id: student_id,
            DailyTelemetryModel.date: date,
            DailyTelemetryModel.catalog_id: catalog_id,
            DailyTelemetryModel.planned_minutes: planned_minutes,
            DailyTelemetryModel.actual_minutes: actual_minutes,
            DailyTelemetryModel.unplanned_minutes: unplanned_minutes,
            DailyTelemetryModel.study_minutes: study_minutes,
            DailyTelemetryModel.review_minutes: review_minutes,
            DailyTelemetryModel.video_minutes: video_minutes,
            DailyTelemetryModel.timed_question_minutes: timed_question_minutes,
            DailyTelemetryModel.practice_question_minutes: practice_question_minutes,
            DailyTelemetryModel.educational_question_minutes: educational_question_minutes,
            DailyTelemetryModel.exam_question_minutes: exam_question_minutes,
            DailyTelemetryModel.review_question_minutes: review_question_minutes,
            DailyTelemetryModel.question_blocks_executed_count: question_blocks_executed_count,
        }
        stmt = (
            pg_insert(DailyTelemetryModel)
            .values(insert_dict)
            .on_conflict_do_update(
                constraint="uq_insight_daily_telemetry_bucket",
                set_={
                    DailyTelemetryModel.planned_minutes: (
                        DailyTelemetryModel.planned_minutes + planned_minutes
                    ),
                    DailyTelemetryModel.actual_minutes: (
                        DailyTelemetryModel.actual_minutes + actual_minutes
                    ),
                    DailyTelemetryModel.unplanned_minutes: (
                        DailyTelemetryModel.unplanned_minutes + unplanned_minutes
                    ),
                    DailyTelemetryModel.study_minutes: (
                        DailyTelemetryModel.study_minutes + study_minutes
                    ),
                    DailyTelemetryModel.review_minutes: (
                        DailyTelemetryModel.review_minutes + review_minutes
                    ),
                    DailyTelemetryModel.video_minutes: (
                        DailyTelemetryModel.video_minutes + video_minutes
                    ),
                    DailyTelemetryModel.timed_question_minutes: (
                        DailyTelemetryModel.timed_question_minutes
                        + timed_question_minutes
                    ),
                    DailyTelemetryModel.practice_question_minutes: (
                        DailyTelemetryModel.practice_question_minutes
                        + practice_question_minutes
                    ),
                    DailyTelemetryModel.educational_question_minutes: (
                        DailyTelemetryModel.educational_question_minutes
                        + educational_question_minutes
                    ),
                    DailyTelemetryModel.exam_question_minutes: (
                        DailyTelemetryModel.exam_question_minutes
                        + exam_question_minutes
                    ),
                    DailyTelemetryModel.review_question_minutes: (
                        DailyTelemetryModel.review_question_minutes
                        + review_question_minutes
                    ),
                    DailyTelemetryModel.question_blocks_executed_count: (
                        DailyTelemetryModel.question_blocks_executed_count
                        + question_blocks_executed_count
                    ),
                },
            )
        )
        await session.execute(stmt)

    async def get_period_telemetry(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        start_date: date,
        end_date: date,
    ) -> list[domain.HabitTelemetrySnapshot]:
        stmt = (
            sa.select(
                DailyTelemetryModel.catalog_id,
                sa.func.sum(DailyTelemetryModel.planned_minutes).label(
                    "planned_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.actual_minutes).label("actual_minutes"),
                sa.func.sum(DailyTelemetryModel.unplanned_minutes).label(
                    "unplanned_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.study_minutes).label("study_minutes"),
                sa.func.sum(DailyTelemetryModel.review_minutes).label("review_minutes"),
                sa.func.sum(DailyTelemetryModel.video_minutes).label("video_minutes"),
                sa.func.sum(DailyTelemetryModel.timed_question_minutes).label(
                    "timed_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.practice_question_minutes).label(
                    "practice_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.educational_question_minutes).label(
                    "educational_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.exam_question_minutes).label(
                    "exam_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.review_question_minutes).label(
                    "review_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.question_blocks_executed_count).label(
                    "question_blocks_executed_count"
                ),
            )
            .where(
                DailyTelemetryModel.student_id == student_id,
                DailyTelemetryModel.date >= start_date,
                DailyTelemetryModel.date <= end_date,
            )
            .group_by(DailyTelemetryModel.catalog_id)
        )
        result = await session.execute(stmt)
        rows = result.tuples().all()

        total_daily_study_expr = (
            DailyTelemetryModel.study_minutes
            + DailyTelemetryModel.review_minutes
            + DailyTelemetryModel.video_minutes
            + DailyTelemetryModel.timed_question_minutes
            + DailyTelemetryModel.practice_question_minutes
            + DailyTelemetryModel.educational_question_minutes
            + DailyTelemetryModel.exam_question_minutes
            + DailyTelemetryModel.review_question_minutes
        ).label("total_study_minutes")

        total_daily_review_expr = (
            DailyTelemetryModel.review_minutes
            + DailyTelemetryModel.review_question_minutes
        ).label("total_review_minutes")

        daily_stmt = sa.select(
            DailyTelemetryModel.catalog_id,
            DailyTelemetryModel.date,
            total_daily_review_expr,
            total_daily_study_expr,
        ).where(
            DailyTelemetryModel.student_id == student_id,
            DailyTelemetryModel.date >= start_date,
            DailyTelemetryModel.date <= end_date,
            (total_daily_review_expr > 0) | (total_daily_study_expr > 0),
        )
        daily_result = await session.execute(daily_stmt)
        daily_rows = daily_result.tuples().all()
        daily_reviews_by_catalog: dict[domain.CatalogId | None, dict[date, int]] = {}
        daily_study_by_catalog: dict[domain.CatalogId | None, dict[date, int]] = {}
        for cat_id, d, rev_mins, total_study in daily_rows:
            if rev_mins > 0:
                daily_reviews_by_catalog.setdefault(cat_id, {})[d] = int(rev_mins)
            if total_study > 0:
                daily_study_by_catalog.setdefault(cat_id, {})[d] = int(total_study)

        return [
            domain.HabitTelemetrySnapshot(
                catalog_id=row[0],
                planned_minutes=int(row[1] or 0),
                actual_minutes=int(row[2] or 0),
                unplanned_minutes=int(row[3] or 0),
                study_minutes=int(row[4] or 0),
                review_minutes=int(row[5] or 0),
                video_minutes=int(row[6] or 0),
                timed_question_minutes=int(row[7] or 0),
                practice_question_minutes=int(row[8] or 0),
                educational_question_minutes=int(row[9] or 0),
                exam_question_minutes=int(row[10] or 0),
                review_question_minutes=int(row[11] or 0),
                question_blocks_executed_count=int(row[12] or 0),
                daily_review_minutes=daily_reviews_by_catalog.get(row[0], {}),
                daily_study_minutes=daily_study_by_catalog.get(row[0], {}),
            )
            for row in rows
        ]

    async def upsert_block_question_result(
        self,
        session: AsyncSession,
        *,
        block_id: UUID,
        student_id: domain.UserId,
        date: date,
        catalog_id: domain.CatalogId,
        question_mode: domain.TelemetryQuestionMode,
        attempted_count: int,
        correct_count: int,
        wrong_count: int,
        unanswered_count: int,
    ) -> None:
        stmt = (
            pg_insert(BlockQuestionResultModel)
            .values(
                {
                    BlockQuestionResultModel.block_id: block_id,
                    BlockQuestionResultModel.student_id: student_id,
                    BlockQuestionResultModel.date: date,
                    BlockQuestionResultModel.catalog_id: catalog_id,
                    BlockQuestionResultModel.question_mode: question_mode.value,
                    BlockQuestionResultModel.attempted_count: attempted_count,
                    BlockQuestionResultModel.correct_count: correct_count,
                    BlockQuestionResultModel.wrong_count: wrong_count,
                    BlockQuestionResultModel.unanswered_count: unanswered_count,
                }
            )
            .on_conflict_do_update(
                index_elements=[BlockQuestionResultModel.block_id],
                set_={
                    BlockQuestionResultModel.date: date,
                    BlockQuestionResultModel.catalog_id: catalog_id,
                    BlockQuestionResultModel.question_mode: question_mode.value,
                    BlockQuestionResultModel.attempted_count: attempted_count,
                    BlockQuestionResultModel.correct_count: correct_count,
                    BlockQuestionResultModel.wrong_count: wrong_count,
                    BlockQuestionResultModel.unanswered_count: unanswered_count,
                },
            )
        )
        await session.execute(stmt)

    async def get_period_question_mode_aggregates(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        start_date: date,
        end_date: date,
        catalog_id: domain.CatalogId | None = None,
    ) -> list[domain.QuestionModeMetricsSnapshot]:
        stmt = (
            sa.select(
                BlockQuestionResultModel.question_mode,
                sa.func.sum(BlockQuestionResultModel.attempted_count).label(
                    "attempted_count"
                ),
                sa.func.sum(BlockQuestionResultModel.correct_count).label(
                    "correct_count"
                ),
                sa.func.sum(BlockQuestionResultModel.wrong_count).label("wrong_count"),
                sa.func.sum(BlockQuestionResultModel.unanswered_count).label(
                    "unanswered_count"
                ),
            )
            .where(
                BlockQuestionResultModel.student_id == student_id,
                BlockQuestionResultModel.date >= start_date,
                BlockQuestionResultModel.date <= end_date,
            )
            .group_by(BlockQuestionResultModel.question_mode)
        )
        if catalog_id is not None:
            stmt = stmt.where(BlockQuestionResultModel.catalog_id == catalog_id)

        result = await session.execute(stmt)
        rows = result.tuples().all()
        return [
            domain.QuestionModeMetricsSnapshot(
                question_mode=row[0],
                attempted_count=int(row[1] or 0),
                correct_count=int(row[2] or 0),
                wrong_count=int(row[3] or 0),
                unanswered_count=int(row[4] or 0),
            )
            for row in rows
        ]

    async def count_period_reported_question_blocks(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        start_date: date,
        end_date: date,
    ) -> int:
        stmt = sa.select(sa.func.count(BlockQuestionResultModel.block_id)).where(
            BlockQuestionResultModel.student_id == student_id,
            BlockQuestionResultModel.date >= start_date,
            BlockQuestionResultModel.date <= end_date,
        )
        result = await session.execute(stmt)
        return int(result.scalar_one_or_none() or 0)

    async def get_period_question_block_summaries(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        start_date: date,
        end_date: date,
    ) -> dict[domain.CatalogId, domain.QuestionBlockTelemetrySummary]:
        """
        -- Query 1: Daily Telemetry Aggregation
        SELECT
            insight_daily_telemetry.catalog_id,
            SUM(insight_daily_telemetry.question_blocks_executed_count) AS total_executed,
            SUM(
                insight_daily_telemetry.timed_question_minutes
                + insight_daily_telemetry.practice_question_minutes
                + insight_daily_telemetry.exam_question_minutes
                + insight_daily_telemetry.educational_question_minutes
            ) AS relevant_minutes
        FROM insight_daily_telemetry
        WHERE insight_daily_telemetry.student_id = :student_id
          AND insight_daily_telemetry.date >= :start_date
          AND insight_daily_telemetry.date <= :end_date
          AND insight_daily_telemetry.catalog_id IS NOT NULL
        GROUP BY insight_daily_telemetry.catalog_id;

        -- Query 2: Block Question Results Aggregation
        SELECT
            insight_block_question_results.catalog_id,
            insight_block_question_results.question_mode,
            COUNT(insight_block_question_results.block_id) AS reported_blocks,
            SUM(insight_block_question_results.attempted_count) AS attempted,
            SUM(insight_block_question_results.correct_count) AS correct
        FROM insight_block_question_results
        WHERE insight_block_question_results.student_id = :student_id
          AND insight_block_question_results.date >= :start_date
          AND insight_block_question_results.date <= :end_date
        GROUP BY
            insight_block_question_results.catalog_id,
            insight_block_question_results.question_mode;
        """
        telemetry_stmt = (
            sa.select(
                DailyTelemetryModel.catalog_id,
                sa.func.sum(DailyTelemetryModel.question_blocks_executed_count).label(
                    "total_executed"
                ),
                sa.func.sum(
                    DailyTelemetryModel.timed_question_minutes
                    + DailyTelemetryModel.practice_question_minutes
                    + DailyTelemetryModel.exam_question_minutes
                    + DailyTelemetryModel.educational_question_minutes
                ).label("relevant_minutes"),
            )
            .where(
                DailyTelemetryModel.student_id == student_id,
                DailyTelemetryModel.date >= start_date,
                DailyTelemetryModel.date <= end_date,
                DailyTelemetryModel.catalog_id.is_not(None),
            )
            .group_by(DailyTelemetryModel.catalog_id)
        )
        t_res = await session.execute(telemetry_stmt)
        telemetry_map: dict[domain.CatalogId, tuple[int, int]] = {
            domain.CatalogId(row[0]): (int(row[1] or 0), int(row[2] or 0))
            for row in t_res.tuples().all()
            if row[0] is not None
        }

        report_stmt = (
            sa.select(
                BlockQuestionResultModel.catalog_id,
                BlockQuestionResultModel.question_mode,
                sa.func.count(BlockQuestionResultModel.block_id).label(
                    "reported_blocks"
                ),
                sa.func.sum(BlockQuestionResultModel.attempted_count).label(
                    "attempted"
                ),
                sa.func.sum(BlockQuestionResultModel.correct_count).label("correct"),
            )
            .where(
                BlockQuestionResultModel.student_id == student_id,
                BlockQuestionResultModel.date >= start_date,
                BlockQuestionResultModel.date <= end_date,
            )
            .group_by(
                BlockQuestionResultModel.catalog_id,
                BlockQuestionResultModel.question_mode,
            )
        )
        r_res = await session.execute(report_stmt)

        cat_reports: dict[domain.CatalogId, CatalogBlockReportStatsDict] = {}
        for row in r_res.tuples().all():
            catalog_id = row[0]
            question_mode = row[1]
            reported_blocks = int(row[2] or 0)
            attempted = int(row[3] or 0)
            correct = int(row[4] or 0)

            stats = cat_reports.setdefault(
                catalog_id,
                {
                    "reported_blocks": 0,
                    "educational_attempted": 0,
                    "educational_correct": 0,
                    "relevant_attempted": 0,
                    "relevant_correct": 0,
                    "total_attempted": 0,
                    "total_correct": 0,
                },
            )
            stats["reported_blocks"] += reported_blocks
            stats["total_attempted"] += attempted
            stats["total_correct"] += correct
            if question_mode is domain.TelemetryQuestionMode.EDUCATIONAL:
                stats["educational_attempted"] += attempted
                stats["educational_correct"] += correct
            if question_mode in (
                domain.TelemetryQuestionMode.EDUCATIONAL,
                domain.TelemetryQuestionMode.TIMED,
                domain.TelemetryQuestionMode.PRACTICE,
                domain.TelemetryQuestionMode.EXAM,
            ):
                stats["relevant_attempted"] += attempted
                stats["relevant_correct"] += correct

        all_catalog_ids = set(telemetry_map.keys()) | set(cat_reports.keys())
        summaries: dict[domain.CatalogId, domain.QuestionBlockTelemetrySummary] = {}

        for cid in all_catalog_ids:
            t_exec, t_rel_mins = telemetry_map.get(cid, (0, 0))
            r_stats: CatalogBlockReportStatsDict = cat_reports.get(
                cid,
                {
                    "reported_blocks": 0,
                    "educational_attempted": 0,
                    "educational_correct": 0,
                    "relevant_attempted": 0,
                    "relevant_correct": 0,
                    "total_attempted": 0,
                    "total_correct": 0,
                },
            )
            summaries[cid] = domain.QuestionBlockTelemetrySummary(
                catalog_id=cid,
                total_executed_blocks=t_exec,
                reported_blocks_count=r_stats["reported_blocks"],
                educational_attempted=r_stats["educational_attempted"],
                educational_correct=r_stats["educational_correct"],
                relevant_attempted=r_stats["relevant_attempted"],
                relevant_correct=r_stats["relevant_correct"],
                relevant_seconds=t_rel_mins * 60,
                total_attempted=r_stats["total_attempted"],
                total_correct=r_stats["total_correct"],
            )

        return summaries

    async def get_eligible_student_ids_chunk(
        self,
        session: AsyncSession,
        *,
        start_date: date,
        end_date: date,
        after_student_id: domain.UserId | None = None,
        limit: int = 100,
    ) -> list[domain.UserId]:
        """
        SELECT active_students.student_id
        FROM (
            SELECT insight_daily_telemetry.student_id
            FROM insight_daily_telemetry
            WHERE insight_daily_telemetry.date >= :start_date
              AND insight_daily_telemetry.date <= :end_date
            UNION
            SELECT insight_completed_exams.student_id
            FROM insight_completed_exams
            WHERE insight_completed_exams.exam_date >= :start_date
              AND insight_completed_exams.exam_date <= :end_date
        ) AS active_students
        WHERE NOT EXISTS (
            SELECT 1
            FROM insight_reports
            WHERE insight_reports.student_id = active_students.student_id
              AND insight_reports.period_start_date = :start_date
              AND insight_reports.period_end_date = :end_date
        )
          [AND active_students.student_id > :after_student_id]
        ORDER BY active_students.student_id ASC
        LIMIT :limit;
        """
        telemetry_students = sa.select(DailyTelemetryModel.student_id).where(
            DailyTelemetryModel.date >= start_date,
            DailyTelemetryModel.date <= end_date,
        )
        exam_students = sa.select(CompletedExamProjectionModel.student_id).where(
            CompletedExamProjectionModel.exam_date >= start_date,
            CompletedExamProjectionModel.exam_date <= end_date,
        )
        active_subquery = telemetry_students.union(exam_students).subquery(
            "active_students"
        )

        not_exists_subquery = sa.select(sa.literal(1)).where(
            InsightReportModel.student_id == active_subquery.c.student_id,
            InsightReportModel.period_start_date == start_date,
            InsightReportModel.period_end_date == end_date,
        )
        stmt = sa.select(active_subquery.c.student_id).where(
            ~not_exists_subquery.exists(),
        )
        if after_student_id is not None:
            stmt = stmt.where(active_subquery.c.student_id > after_student_id)

        stmt = stmt.order_by(active_subquery.c.student_id.asc()).limit(limit)
        result = await session.execute(stmt)

        return list(result.scalars().all())

    async def get_students_habit_telemetry_flags(
        self,
        session: AsyncSession,
        *,
        student_ids: list[domain.UserId],
        start_date: date,
        end_date: date,
    ) -> dict[domain.UserId, bool]:
        if not student_ids:
            empty_map: dict[domain.UserId, bool] = {}
            return empty_map

        stmt = (
            sa.select(
                DailyTelemetryModel.student_id,
                sa.func.coalesce(
                    sa.func.bool_or(DailyTelemetryModel.actual_minutes > 0),
                    False,
                ).label("has_habit_telemetry"),
            )
            .where(
                DailyTelemetryModel.student_id.in_(student_ids),
                DailyTelemetryModel.date >= start_date,
                DailyTelemetryModel.date <= end_date,
            )
            .group_by(DailyTelemetryModel.student_id)
        )
        result = await session.execute(stmt)
        result_map: dict[domain.UserId, bool] = {
            row[0]: bool(row[1]) for row in result.tuples().all()
        }

        return result_map

    async def batch_get_telemetry_for_students(
        self,
        session: AsyncSession,
        *,
        student_ids: list[domain.UserId],
        start_date: date,
        end_date: date,
    ) -> dict[domain.UserId, list[domain.HabitTelemetrySnapshot]]:
        if not student_ids:
            return {}

        stmt = (
            sa.select(
                DailyTelemetryModel.student_id,
                DailyTelemetryModel.catalog_id,
                sa.func.sum(DailyTelemetryModel.planned_minutes).label(
                    "planned_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.actual_minutes).label("actual_minutes"),
                sa.func.sum(DailyTelemetryModel.unplanned_minutes).label(
                    "unplanned_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.study_minutes).label("study_minutes"),
                sa.func.sum(DailyTelemetryModel.review_minutes).label("review_minutes"),
                sa.func.sum(DailyTelemetryModel.video_minutes).label("video_minutes"),
                sa.func.sum(DailyTelemetryModel.timed_question_minutes).label(
                    "timed_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.practice_question_minutes).label(
                    "practice_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.educational_question_minutes).label(
                    "educational_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.exam_question_minutes).label(
                    "exam_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.review_question_minutes).label(
                    "review_question_minutes"
                ),
                sa.func.sum(DailyTelemetryModel.question_blocks_executed_count).label(
                    "question_blocks_executed_count"
                ),
            )
            .where(
                DailyTelemetryModel.student_id.in_(student_ids),
                DailyTelemetryModel.date >= start_date,
                DailyTelemetryModel.date <= end_date,
            )
            .group_by(DailyTelemetryModel.student_id, DailyTelemetryModel.catalog_id)
        )
        result = await session.execute(stmt)
        rows = result.tuples().all()

        mapped: dict[domain.UserId, list[domain.HabitTelemetrySnapshot]] = {
            s_id: [] for s_id in student_ids
        }
        for row in rows:
            student_id = row[0]
            snapshot = domain.HabitTelemetrySnapshot(
                catalog_id=row[1],
                planned_minutes=int(row[2] or 0),
                actual_minutes=int(row[3] or 0),
                unplanned_minutes=int(row[4] or 0),
                study_minutes=int(row[5] or 0),
                review_minutes=int(row[6] or 0),
                video_minutes=int(row[7] or 0),
                timed_question_minutes=int(row[8] or 0),
                practice_question_minutes=int(row[9] or 0),
                educational_question_minutes=int(row[10] or 0),
                exam_question_minutes=int(row[11] or 0),
                review_question_minutes=int(row[12] or 0),
                question_blocks_executed_count=int(row[13] or 0),
            )
            if student_id in mapped:
                mapped[student_id].append(snapshot)
            else:
                mapped[student_id] = [snapshot]

        return mapped

    async def record_completed_exam(
        self,
        session: AsyncSession,
        *,
        exam_analysis_id: domain.ExamAnalysisId,
        student_id: domain.UserId,
        exam_title: str,
        exam_date: date,
        subjects: list[domain.CompletedExamSubjectDict] | None = None,
    ) -> None:
        values_dict: dict[Any, Any] = {
            CompletedExamProjectionModel.exam_analysis_id: exam_analysis_id,
            CompletedExamProjectionModel.student_id: student_id,
            CompletedExamProjectionModel.exam_title: exam_title,
            CompletedExamProjectionModel.exam_date: exam_date,
            CompletedExamProjectionModel.subjects: subjects or [],
        }
        stmt = (
            pg_insert(CompletedExamProjectionModel)
            .values(values_dict)
            .on_conflict_do_update(
                index_elements=[CompletedExamProjectionModel.exam_analysis_id],
                set_={
                    CompletedExamProjectionModel.exam_title: exam_title,
                    CompletedExamProjectionModel.exam_date: exam_date,
                    CompletedExamProjectionModel.subjects: subjects or [],
                },
            )
        )
        await session.execute(stmt)

    async def get_completed_exams_for_students(
        self,
        session: AsyncSession,
        *,
        student_ids: list[domain.UserId],
        start_date: date,
        end_date: date,
    ) -> dict[domain.UserId, list[CompletedExamRecord]]:
        if not student_ids:
            empty_map: dict[domain.UserId, list[CompletedExamRecord]] = {}
            return empty_map

        stmt = (
            sa.select(CompletedExamProjectionModel)
            .where(
                CompletedExamProjectionModel.student_id.in_(student_ids),
                CompletedExamProjectionModel.exam_date >= start_date,
                CompletedExamProjectionModel.exam_date <= end_date,
            )
            .order_by(
                CompletedExamProjectionModel.student_id.asc(),
                CompletedExamProjectionModel.exam_date.asc(),
            )
        )
        result = await session.execute(stmt)
        models = result.scalars().all()

        exam_map: dict[domain.UserId, list[CompletedExamRecord]] = {
            s_id: [] for s_id in student_ids
        }
        for m in models:
            exam_map[m.student_id].append(
                CompletedExamRecord(
                    exam_analysis_id=m.exam_analysis_id,
                    student_id=m.student_id,
                    exam_title=m.exam_title,
                    exam_date=m.exam_date,
                    subjects=list(m.subjects or []),
                    created_at=m.created_at,
                )
            )

        return exam_map

    async def get_completed_exams_by_ids(
        self,
        session: AsyncSession,
        *,
        exam_ids: tuple[domain.ExamAnalysisId, ...],
    ) -> list[CompletedExamRecord]:
        if not exam_ids:
            return []

        stmt = sa.select(CompletedExamProjectionModel).where(
            CompletedExamProjectionModel.exam_analysis_id.in_(exam_ids)
        )
        result = await session.execute(stmt)
        models = result.scalars().all()
        return [
            CompletedExamRecord(
                exam_analysis_id=m.exam_analysis_id,
                student_id=m.student_id,
                exam_title=m.exam_title,
                exam_date=m.exam_date,
                subjects=list(m.subjects or []),
                created_at=m.created_at,
            )
            for m in models
        ]

    async def batch_add_reports(
        self,
        session: AsyncSession,
        *,
        reports: list[domain.InsightReport],
    ) -> None:
        if not reports:
            return

        report_rows: list[dict[Any, Any]] = [
            {
                InsightReportModel.id: r.id,
                InsightReportModel.student_id: r.student_id,
                InsightReportModel.period_start_date: r.period_start_date,
                InsightReportModel.period_end_date: r.period_end_date,
                InsightReportModel.status: r.status,
                InsightReportModel.report_content: serialize_report_content(
                    general_narrative=r.general_narrative,
                    summary=r.summary,
                    sections=r.sections,
                    courses=r.courses,
                ),
                InsightReportModel.has_habit_telemetry: r.has_habit_telemetry,
                InsightReportModel.reviewed_by_user_id: r.reviewed_by_user_id,
                InsightReportModel.counselor_reviewed_at: r.counselor_reviewed_at,
                InsightReportModel.published_at: r.published_at,
            }
            for r in reports
        ]
        stmt = (
            pg_insert(InsightReportModel)
            .values(report_rows)
            .on_conflict_do_nothing(
                index_elements=[
                    InsightReportModel.student_id,
                    InsightReportModel.period_start_date,
                    InsightReportModel.period_end_date,
                ]
            )
        )
        await session.execute(stmt)

        exam_rows: list[dict[Any, Any]] = []
        for r in reports:
            for exam_id in r.exam_analysis_ids:
                exam_rows.append(
                    {
                        InsightReportExamModel.report_id: r.id,
                        InsightReportExamModel.exam_analysis_id: exam_id,
                    }
                )
        if exam_rows:
            exams_stmt = (
                pg_insert(InsightReportExamModel)
                .values(exam_rows)
                .on_conflict_do_nothing(
                    index_elements=[
                        InsightReportExamModel.report_id,
                        InsightReportExamModel.exam_analysis_id,
                    ]
                )
            )
            await session.execute(exams_stmt)

    async def update_report_content(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
        status: domain.InsightReportStatus,
        report_content: domain.ReportContentDict,
        published_at: datetime | None = None,
    ) -> None:
        values_dict: dict[Any, Any] = {
            InsightReportModel.status: status,
            InsightReportModel.report_content: report_content,
        }
        if published_at is not None:
            values_dict[InsightReportModel.published_at] = published_at

        stmt = (
            sa.update(InsightReportModel)
            .where(InsightReportModel.id == id)
            .values(values_dict)
        )
        await session.execute(stmt)

    async def update_report(
        self,
        session: AsyncSession,
        *,
        report: domain.InsightReport,
    ) -> None:
        report_content = serialize_report_content(
            general_narrative=report.general_narrative,
            summary=report.summary,
            sections=report.sections,
            courses=report.courses,
        )
        values_dict: dict[Any, Any] = {
            InsightReportModel.status: report.status,
            InsightReportModel.report_content: report_content,
            InsightReportModel.reviewed_by_user_id: report.reviewed_by_user_id,
            InsightReportModel.counselor_reviewed_at: report.counselor_reviewed_at,
            InsightReportModel.counselor_read_at: report.counselor_read_at,
            InsightReportModel.published_at: report.published_at,
            InsightReportModel.updated_at: report.updated_at,
        }
        stmt = (
            sa.update(InsightReportModel)
            .where(InsightReportModel.id == report.id)
            .values(values_dict)
        )
        await session.execute(stmt)
