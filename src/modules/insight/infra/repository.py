from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal, TypedDict
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from src.shared.const import DBLock

from .. import domain
from .db_models import (
    BlockQuestionResultModel,
    CompletedExamProjectionModel,
    DailyTelemetryModel,
    EventReceiptModel,
    InsightGenerationRunModel,
    InsightReportExamModel,
    InsightReportModel,
    StudentPatternModel,
    StudentPrescriptionModel,
    StudyPlanProjectionModel,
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
            "catalog_scope": s.catalog_scope.value,
            "subject_id": str(s.subject_id or s.catalog_id),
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
        catalog_id_val = domain.CatalogId(UUID(str(s["catalog_id"])))
        section = domain.InsightReportSection(
            section_id=str(s["section_id"]),
            category=domain.InsightCategory(s["category"]),
            pattern_type=domain.PatternType(s["pattern_type"]),
            catalog_id=catalog_id_val,
            catalog_scope=domain.CatalogScope(s["catalog_scope"]),
            subject_id=domain.CatalogId(UUID(str(s["subject_id"]))),
            headline=str(s["headline"]),
            narrative=str(s["narrative"]),
            evidence=evidence,
            recommendation=recommendation,
        )
        sections_list.append(section)

    sections_by_id: dict[str, domain.InsightReportSection] = {
        sec.section_id: sec for sec in sections_list
    }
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
    generation_run_id: domain.GenerationRunId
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
class InsightGenerationRunRecord:
    id: domain.GenerationRunId
    period_start_date: date
    period_end_date: date
    requested_by_user_id: domain.UserId
    status: domain.GenerationRunStatus
    last_processed_student_id: domain.UserId | None
    reports_created_count: int
    nudges_emitted_count: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class StudentPatternRecord:
    id: domain.PatternTrackerId
    student_id: domain.UserId
    pattern_type: domain.PatternType
    catalog_id: domain.CatalogId
    catalog_scope: domain.CatalogScope
    subject_id: domain.CatalogId
    status: domain.PatternStatus
    occurrences_count: int
    consecutive_clean_count: int
    first_detected_at: datetime
    last_detected_at: datetime
    resolved_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class PlannedBlockInput:
    block_id: domain.PlanBlockId
    catalog_id: domain.CatalogId
    block_kind: domain.TelemetryBlockKind
    planned_minutes: int
    question_mode: domain.TelemetryQuestionMode | None = None


@dataclass(frozen=True, kw_only=True)
class CompletedExamRecord:
    exam_analysis_id: domain.ExamAnalysisId
    student_id: domain.UserId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.InsightExamProvider
    curriculum_id: domain.CurriculumId
    exam_season_id: domain.ExamSeasonId
    exam_title: str
    exam_date: date
    subjects: list[domain.CompletedExamSubjectDict]
    created_at: datetime


class _CatalogTelemetryTotalsDict(TypedDict):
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


class _CatalogBlockReportStatsDict(TypedDict):
    reported_blocks: int
    educational_attempted: int
    educational_correct: int
    relevant_attempted: int
    relevant_correct: int
    total_attempted: int
    total_correct: int


def _serialize_planned_blocks(
    blocks: Sequence[PlannedBlockInput],
) -> list[domain.PlannedBlockProjectionDict]:
    serialized: list[domain.PlannedBlockProjectionDict] = []
    for block in blocks:
        item: domain.PlannedBlockProjectionDict = {
            "block_id": str(block.block_id),
            "catalog_id": str(block.catalog_id),
            "block_kind": block.block_kind.value,
            "planned_minutes": block.planned_minutes,
            "question_mode": (
                block.question_mode.value if block.question_mode is not None else None
            ),
        }
        serialized.append(item)

    return serialized


def _accumulate_block_deltas(
    *,
    blocks: Sequence[domain.PlannedBlockProjectionDict],
    target_date: date,
    sign: Literal[1, -1],  # +1 adds planned minutes, -1 reverses removed ones
    deltas: dict[tuple[date, domain.CatalogId], int],
) -> None:
    for block in blocks:
        mins = int(block.get("planned_minutes", 0))
        if mins <= 0:
            continue

        catalog_id = domain.CatalogId(UUID(str(block["catalog_id"])))
        key = (target_date, catalog_id)
        deltas[key] = deltas.get(key, 0) + (sign * mins)


def _map_to_domain_prescription(
    model: StudentPrescriptionModel,
    catalog_id: domain.CatalogId,
) -> domain.StudentPrescription:
    return domain.StudentPrescription(
        id=model.id,
        pattern_id=model.pattern_id,
        report_id=model.report_id,
        prescription_type=model.prescription_type,
        target_catalog_id=catalog_id,
        target_minutes=model.target_minutes,
        current_completed_minutes=model.current_completed_minutes,
        compliance_status=model.compliance_status,
        outcome_status=model.outcome_status,
        activation_status=model.activation_status,
        baseline_error_count=model.baseline_error_count,
        baseline_error_rate=model.baseline_error_rate,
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
        catalog_scope=model.catalog_scope,
        subject_id=model.subject_id,
        status=model.status,
        occurrences_count=model.occurrences_count,
        consecutive_clean_count=model.consecutive_clean_count,
        first_detected_at=model.first_detected_at,
        last_detected_at=model.last_detected_at,
        resolved_at=model.resolved_at,
    )


def _map_to_domain_generation_run(
    model: InsightGenerationRunModel,
) -> domain.InsightGenerationRun:
    return domain.InsightGenerationRun(
        id=model.id,
        period_start_date=model.period_start_date,
        period_end_date=model.period_end_date,
        requested_by_user_id=model.requested_by_user_id,
        status=model.status,
        last_processed_student_id=model.last_processed_student_id,
        reports_created_count=model.reports_created_count,
        nudges_emitted_count=model.nudges_emitted_count,
        error_message=model.error_message,
        started_at=model.started_at,
        completed_at=model.completed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def _map_to_generation_run_record(
    model: InsightGenerationRunModel,
) -> InsightGenerationRunRecord:
    return InsightGenerationRunRecord(
        id=model.id,
        period_start_date=model.period_start_date,
        period_end_date=model.period_end_date,
        requested_by_user_id=model.requested_by_user_id,
        status=model.status,
        last_processed_student_id=model.last_processed_student_id,
        reports_created_count=model.reports_created_count,
        nudges_emitted_count=model.nudges_emitted_count,
        error_message=model.error_message,
        started_at=model.started_at,
        completed_at=model.completed_at,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class PostgresInsightRepository:
    async def add_generation_run(
        self,
        session: AsyncSession,
        *,
        run: domain.InsightGenerationRun,
    ) -> None:
        values_dict: dict[Any, Any] = {
            InsightGenerationRunModel.id: run.id,
            InsightGenerationRunModel.period_start_date: run.period_start_date,
            InsightGenerationRunModel.period_end_date: run.period_end_date,
            InsightGenerationRunModel.requested_by_user_id: run.requested_by_user_id,
            InsightGenerationRunModel.status: run.status,
            InsightGenerationRunModel.last_processed_student_id: (
                run.last_processed_student_id
            ),
            InsightGenerationRunModel.reports_created_count: run.reports_created_count,
            InsightGenerationRunModel.nudges_emitted_count: run.nudges_emitted_count,
            InsightGenerationRunModel.error_message: run.error_message,
            InsightGenerationRunModel.started_at: run.started_at,
            InsightGenerationRunModel.completed_at: run.completed_at,
            InsightGenerationRunModel.created_at: run.created_at,
            InsightGenerationRunModel.updated_at: run.updated_at,
        }
        stmt = sa.insert(InsightGenerationRunModel).values(values_dict)
        try:
            await session.execute(stmt)
        except IntegrityError as exc:
            orig = exc.orig
            cause = getattr(orig, "__cause__", None)
            pgcode = (
                getattr(orig, "pgcode", None)
                or getattr(orig, "sqlstate", None)
                or getattr(cause, "sqlstate", None)
            )
            if pgcode == "23P01" or "ex_insight_generation_runs_no_overlap" in str(exc):
                raise domain.OverlappingGenerationPeriodError() from exc

            raise

    async def get_generation_run_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.GenerationRunId,
    ) -> domain.InsightGenerationRun | None:
        stmt = sa.select(InsightGenerationRunModel).where(
            InsightGenerationRunModel.id == id
        )
        model = await session.scalar(stmt)
        if model is None:
            return None

        return _map_to_domain_generation_run(model)

    async def get_generation_run_record_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.GenerationRunId,
    ) -> InsightGenerationRunRecord | None:
        stmt = sa.select(InsightGenerationRunModel).where(
            InsightGenerationRunModel.id == id
        )
        model = await session.scalar(stmt)
        if model is None:
            return None
        return _map_to_generation_run_record(model)

    async def list_generation_runs(
        self,
        session: AsyncSession,
        *,
        limit: int = 20,
    ) -> list[InsightGenerationRunRecord]:
        stmt = (
            sa.select(InsightGenerationRunModel)
            .order_by(
                InsightGenerationRunModel.created_at.desc(),
                InsightGenerationRunModel.id.desc(),
            )
            .limit(limit)
        )
        models = (await session.execute(stmt)).scalars().all()
        return [_map_to_generation_run_record(m) for m in models]

    async def update_generation_run(
        self,
        session: AsyncSession,
        *,
        run: domain.InsightGenerationRun,
    ) -> None:
        values_dict: dict[Any, Any] = {
            InsightGenerationRunModel.status: run.status,
            InsightGenerationRunModel.last_processed_student_id: (
                run.last_processed_student_id
            ),
            InsightGenerationRunModel.reports_created_count: run.reports_created_count,
            InsightGenerationRunModel.nudges_emitted_count: run.nudges_emitted_count,
            InsightGenerationRunModel.error_message: run.error_message,
            InsightGenerationRunModel.started_at: run.started_at,
            InsightGenerationRunModel.completed_at: run.completed_at,
            InsightGenerationRunModel.updated_at: run.updated_at,
        }
        stmt = (
            sa.update(InsightGenerationRunModel)
            .where(InsightGenerationRunModel.id == run.id)
            .values(values_dict)
        )
        await session.execute(stmt)

    async def advance_generation_run_progress(
        self,
        session: AsyncSession,
        *,
        run_id: domain.GenerationRunId,
        last_processed_student_id: domain.UserId,
        reports_created_delta: int,
        nudges_emitted_delta: int,
        updated_at: datetime,
    ) -> None:
        values_dict: dict[Any, Any] = {
            InsightGenerationRunModel.last_processed_student_id: (
                last_processed_student_id
            ),
            InsightGenerationRunModel.reports_created_count: (
                InsightGenerationRunModel.reports_created_count
                + max(0, reports_created_delta)
            ),
            InsightGenerationRunModel.nudges_emitted_count: (
                InsightGenerationRunModel.nudges_emitted_count
                + max(0, nudges_emitted_delta)
            ),
            InsightGenerationRunModel.updated_at: updated_at,
        }
        stmt = (
            sa.update(InsightGenerationRunModel)
            .where(InsightGenerationRunModel.id == run_id)
            .values(values_dict)
        )
        await session.execute(stmt)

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

    async def get_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
    ) -> domain.InsightReport | None:
        """
        SELECT
            insight_reports.*,
            (
                SELECT COALESCE(
                    ARRAY_AGG(
                        insight_report_exams.exam_analysis_id
                        ORDER BY insight_report_exams.created_at ASC
                    ),
                    ARRAY[]::uuid[]
                )
                FROM insight_report_exams
                WHERE insight_report_exams.report_id = insight_reports.id
            ) AS exam_analysis_ids
        FROM insight_reports
        WHERE insight_reports.id = :id;
        """
        exam_ids_subq = (
            sa.select(
                sa.func.coalesce(
                    sa.func.array_agg(
                        postgresql.aggregate_order_by(
                            InsightReportExamModel.exam_analysis_id,
                            InsightReportExamModel.created_at.asc(),
                        )
                    ),
                    sa.literal([], type_=postgresql.ARRAY(sa.Uuid(as_uuid=True))),
                )
            )
            .where(InsightReportExamModel.report_id == InsightReportModel.id)
            .correlate(InsightReportModel)
            .scalar_subquery()
            .label("exam_analysis_ids")
        )
        stmt = sa.select(InsightReportModel, exam_ids_subq).where(
            InsightReportModel.id == id
        )
        row = (await session.execute(stmt)).tuples().one_or_none()
        if row is None:
            return None

        model, raw_exam_ids = row
        exam_ids: tuple[domain.ExamAnalysisId, ...] = tuple(
            domain.ExamAnalysisId(eid) for eid in (raw_exam_ids or ())
        )
        general_narrative, summary, sections, courses = deserialize_report_content(
            model.report_content
        )

        return domain.InsightReport(
            id=model.id,
            generation_run_id=model.generation_run_id,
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

    async def get_report_record_by_id(
        self,
        session: AsyncSession,
        *,
        id: domain.InsightReportId,
    ) -> InsightReportRecord | None:
        stmt = sa.select(InsightReportModel).where(InsightReportModel.id == id)
        model = await session.scalar(stmt)
        if model is None:
            return None

        return InsightReportRecord(
            id=model.id,
            generation_run_id=model.generation_run_id,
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
        db_lock: DBLock,
    ) -> list[domain.InsightReportId]:
        ready = InsightReportModel.status == domain.InsightReportStatus.GENERATING
        stale = sa.and_(
            InsightReportModel.status == domain.InsightReportStatus.SYNTHESIZING,
            InsightReportModel.updated_at <= stale_before,
        )
        claimable_query = (
            sa.select(InsightReportModel.id)
            .where(sa.or_(ready, stale))
            .order_by(
                InsightReportModel.created_at.asc(),
                InsightReportModel.id.asc(),
            )
            .limit(batch_size)
        )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            claimable_query = claimable_query.with_for_update(
                skip_locked=db_lock.skip_locked
            )

        stmt = (
            sa.update(InsightReportModel)
            .where(InsightReportModel.id.in_(claimable_query.scalar_subquery()))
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
                catalog_scope=m.catalog_scope,
                subject_id=m.subject_id,
                status=m.status,
                occurrences_count=m.occurrences_count,
                consecutive_clean_count=m.consecutive_clean_count,
                first_detected_at=m.first_detected_at,
                last_detected_at=m.last_detected_at,
                resolved_at=m.resolved_at,
            )
            for m in models
        ]

    async def get_habit_ledger(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        catalog_ids: frozenset[domain.CatalogId] | None = None,
    ) -> domain.StudentHabitLedger:
        stmt = (
            sa.select(StudentPatternModel, sa.Nullable(StudentPrescriptionModel))
            .select_from(StudentPatternModel)
            .outerjoin(
                StudentPrescriptionModel,
                sa.and_(
                    StudentPrescriptionModel.pattern_id == StudentPatternModel.id,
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
        if catalog_ids is not None:
            stmt = stmt.where(StudentPatternModel.catalog_id.in_(catalog_ids))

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
        ordered_patterns = sorted(
            ledger.patterns.values(),
            key=lambda p: (p.pattern_type.value, str(p.catalog_id)),
        )
        if ordered_patterns:
            pattern_rows: list[dict[Any, Any]] = [
                {
                    StudentPatternModel.id: p.id,
                    StudentPatternModel.student_id: p.student_id,
                    StudentPatternModel.pattern_type: p.pattern_type,
                    StudentPatternModel.catalog_id: p.catalog_id,
                    StudentPatternModel.catalog_scope: p.catalog_scope,
                    StudentPatternModel.subject_id: p.subject_id,
                    StudentPatternModel.status: p.status,
                    StudentPatternModel.occurrences_count: p.occurrences_count,
                    StudentPatternModel.consecutive_clean_count: (
                        p.consecutive_clean_count
                    ),
                    StudentPatternModel.first_detected_at: p.first_detected_at,
                    StudentPatternModel.last_detected_at: p.last_detected_at,
                    StudentPatternModel.resolved_at: p.resolved_at,
                }
                for p in ordered_patterns
            ]
            pat_insert = pg_insert(StudentPatternModel).values(pattern_rows)
            pat_stmt = pat_insert.on_conflict_do_update(
                constraint="uq_insight_student_patterns_key",
                set_={
                    StudentPatternModel.occurrences_count: (
                        pat_insert.excluded.occurrences_count
                    ),
                    StudentPatternModel.consecutive_clean_count: (
                        pat_insert.excluded.consecutive_clean_count
                    ),
                    StudentPatternModel.status: pat_insert.excluded.status,
                    StudentPatternModel.last_detected_at: (
                        pat_insert.excluded.last_detected_at
                    ),
                    StudentPatternModel.resolved_at: pat_insert.excluded.resolved_at,
                },
            )
            await session.execute(pat_stmt)

        ordered_prescriptions = sorted(
            ledger.prescriptions,
            key=lambda pr: str(pr.id),
        )
        if ordered_prescriptions:
            presc_rows: list[dict[Any, Any]] = [
                {
                    StudentPrescriptionModel.id: pr.id,
                    StudentPrescriptionModel.pattern_id: pr.pattern_id,
                    StudentPrescriptionModel.report_id: pr.report_id,
                    StudentPrescriptionModel.prescription_type: pr.prescription_type,
                    StudentPrescriptionModel.target_minutes: pr.target_minutes,
                    StudentPrescriptionModel.current_completed_minutes: (
                        pr.current_completed_minutes
                    ),
                    StudentPrescriptionModel.compliance_status: pr.compliance_status,
                    StudentPrescriptionModel.outcome_status: pr.outcome_status,
                    StudentPrescriptionModel.activation_status: pr.activation_status,
                    StudentPrescriptionModel.baseline_error_count: (
                        pr.baseline_error_count
                    ),
                    StudentPrescriptionModel.baseline_error_rate: (
                        pr.baseline_error_rate
                    ),
                    StudentPrescriptionModel.prescribed_at: pr.created_at,
                    StudentPrescriptionModel.evaluated_at: pr.evaluated_at,
                }
                for pr in ordered_prescriptions
            ]
            presc_insert = pg_insert(StudentPrescriptionModel).values(presc_rows)
            presc_stmt = presc_insert.on_conflict_do_update(
                index_elements=[StudentPrescriptionModel.id],
                set_={
                    StudentPrescriptionModel.current_completed_minutes: (
                        presc_insert.excluded.current_completed_minutes
                    ),
                    StudentPrescriptionModel.compliance_status: (
                        presc_insert.excluded.compliance_status
                    ),
                    StudentPrescriptionModel.outcome_status: (
                        presc_insert.excluded.outcome_status
                    ),
                    StudentPrescriptionModel.activation_status: (
                        presc_insert.excluded.activation_status
                    ),
                    StudentPrescriptionModel.evaluated_at: (
                        presc_insert.excluded.evaluated_at
                    ),
                },
            )
            await session.execute(presc_stmt)

    async def get_pre_exam_review_minutes_by_date_map(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        exam_dates: Sequence[date],
        window_days: int,
    ) -> dict[date, dict[domain.CatalogId, int]]:
        if not exam_dates:
            empty_by_date: dict[date, dict[domain.CatalogId, int]] = {}
            return empty_by_date

        unique_exam_dates = sorted(set(exam_dates))
        min_date = min(unique_exam_dates) - timedelta(days=window_days)
        max_date = max(unique_exam_dates)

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
            DailyTelemetryModel.catalog_id.is_not(None),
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
            for cat_id, cat_daily in daily_by_cat.items():
                date_map[cat_id] = sum(cat_daily.get(d, 0) for d in window_dates)
            result[ed] = date_map

        return result

    async def get_preceding_period_completed_exams(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        period_start_date: date,
        window_days: int = 14,
    ) -> list[CompletedExamRecord]:
        primary_start = period_start_date - timedelta(days=window_days)
        anchor = (
            sa.select(
                sa.func.max(CompletedExamProjectionModel.exam_date).label("latest_date")
            )
            .where(
                CompletedExamProjectionModel.student_id == student_id,
                CompletedExamProjectionModel.exam_date < period_start_date,
            )
            .cte("anchor")
        )
        stmt = (
            sa.select(CompletedExamProjectionModel)
            .join(anchor, anchor.c.latest_date.is_not(None))
            .where(
                CompletedExamProjectionModel.student_id == student_id,
                CompletedExamProjectionModel.exam_date <= anchor.c.latest_date,
                CompletedExamProjectionModel.exam_date
                >= sa.case(
                    (anchor.c.latest_date >= primary_start, primary_start),
                    else_=anchor.c.latest_date - sa.literal(window_days),
                ),
            )
            .order_by(CompletedExamProjectionModel.exam_date.asc())
        )
        models = (await session.execute(stmt)).scalars().all()
        return [
            CompletedExamRecord(
                exam_analysis_id=m.exam_analysis_id,
                student_id=m.student_id,
                scheduled_exam_id=m.scheduled_exam_id,
                provider=m.provider,
                curriculum_id=m.curriculum_id,
                exam_season_id=m.exam_season_id,
                exam_title=m.exam_title,
                exam_date=m.exam_date,
                subjects=list(m.subjects or []),
                created_at=m.created_at,
            )
            for m in models
        ]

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
                    StudentPrescriptionModel.compliance_status: (
                        domain.ComplianceStatus.IGNORED
                    ),
                    StudentPrescriptionModel.evaluated_at: at,
                }
            )
        )
        await session.execute(stmt)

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
            DailyTelemetryModel.educational_question_minutes: (
                educational_question_minutes
            ),
            DailyTelemetryModel.exam_question_minutes: exam_question_minutes,
            DailyTelemetryModel.review_question_minutes: review_question_minutes,
            DailyTelemetryModel.question_blocks_executed_count: (
                question_blocks_executed_count
            ),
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

    async def _apply_planned_minute_deltas(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        deltas: dict[tuple[date, domain.CatalogId], int],
    ) -> None:
        ordered_items = sorted(
            deltas.items(),
            key=lambda item: (item[0][0], str(item[0][1])),
        )
        positive_rows: list[dict[Any, Any]] = []
        negative_rows: list[tuple[date, domain.CatalogId, int]] = []

        for (target_date, catalog_id), delta_minutes in ordered_items:
            if delta_minutes > 0:
                positive_rows.append(
                    {
                        DailyTelemetryModel.id: domain.DailyTelemetryId(uuid7()),
                        DailyTelemetryModel.student_id: student_id,
                        DailyTelemetryModel.date: target_date,
                        DailyTelemetryModel.catalog_id: catalog_id,
                        DailyTelemetryModel.planned_minutes: delta_minutes,
                    }
                )
            elif delta_minutes < 0:
                negative_rows.append((target_date, catalog_id, delta_minutes))

        if positive_rows:
            pos_insert = pg_insert(DailyTelemetryModel).values(positive_rows)
            pos_stmt = pos_insert.on_conflict_do_update(
                constraint="uq_insight_daily_telemetry_bucket",
                set_={
                    DailyTelemetryModel.planned_minutes: (
                        DailyTelemetryModel.planned_minutes
                        + pos_insert.excluded.planned_minutes
                    ),
                },
            )
            await session.execute(pos_stmt)

        if negative_rows:
            values_table = sa.values(
                sa.column("target_date", sa.Date),
                sa.column("catalog_id", sa.Uuid(as_uuid=True)),
                sa.column("delta_minutes", sa.Integer),
                name="planned_deltas",
            ).data(negative_rows)
            neg_stmt = (
                sa.update(DailyTelemetryModel)
                .where(
                    DailyTelemetryModel.student_id == student_id,
                    DailyTelemetryModel.date == values_table.c.target_date,
                    DailyTelemetryModel.catalog_id == values_table.c.catalog_id,
                )
                .values(
                    {
                        DailyTelemetryModel.planned_minutes: sa.func.greatest(
                            0,
                            DailyTelemetryModel.planned_minutes
                            + values_table.c.delta_minutes,
                        ),
                    }
                )
            )
            await session.execute(neg_stmt)

    async def apply_study_plan_created(
        self,
        session: AsyncSession,
        *,
        plan_id: domain.PlanId,
        student_id: domain.UserId,
        creator_id: domain.UserId,
        plan_date: date,
        occurred_at: datetime,
        blocks: Sequence[PlannedBlockInput],
    ) -> None:
        serialized_blocks = _serialize_planned_blocks(blocks)
        insert_values: dict[Any, Any] = {
            StudyPlanProjectionModel.plan_id: plan_id,
            StudyPlanProjectionModel.student_id: student_id,
            StudyPlanProjectionModel.creator_id: creator_id,
            StudyPlanProjectionModel.plan_date: plan_date,
            StudyPlanProjectionModel.plan_created_at: occurred_at,
            StudyPlanProjectionModel.blocks: serialized_blocks,
            StudyPlanProjectionModel.revision: 1,
            StudyPlanProjectionModel.is_deleted: False,
        }
        inserted_id = await session.scalar(
            pg_insert(StudyPlanProjectionModel)
            .values(insert_values)
            .on_conflict_do_nothing(index_elements=[StudyPlanProjectionModel.plan_id])
            .returning(StudyPlanProjectionModel.plan_id)
        )
        if inserted_id is None:
            # Out-of-order Revised/Deleted already created the row; backfill earlier creation timestamp only.
            backfill_values = {
                StudyPlanProjectionModel.plan_created_at: occurred_at,
            }
            await session.execute(
                sa.update(StudyPlanProjectionModel)
                .where(
                    StudyPlanProjectionModel.plan_id == plan_id,
                    StudyPlanProjectionModel.plan_created_at > occurred_at,
                )
                .values(backfill_values)
            )

            return

        deltas: dict[tuple[date, domain.CatalogId], int] = {}
        _accumulate_block_deltas(
            blocks=serialized_blocks,
            target_date=plan_date,
            sign=1,
            deltas=deltas,
        )
        await self._apply_planned_minute_deltas(
            session, student_id=student_id, deltas=deltas
        )

    async def apply_study_plan_revised(
        self,
        session: AsyncSession,
        *,
        plan_id: domain.PlanId,
        student_id: domain.UserId,
        creator_id: domain.UserId,
        revision: int,
        plan_date: date | None,
        occurred_at: datetime,
        blocks: Sequence[PlannedBlockInput],
    ) -> None:
        serialized_blocks = _serialize_planned_blocks(blocks)
        existing = await session.scalar(
            sa.select(StudyPlanProjectionModel)
            .where(StudyPlanProjectionModel.plan_id == plan_id)
            .with_for_update()
        )
        if existing is None:
            if plan_date is None:
                return

            insert_values: dict[Any, Any] = {
                StudyPlanProjectionModel.plan_id: plan_id,
                StudyPlanProjectionModel.student_id: student_id,
                StudyPlanProjectionModel.creator_id: creator_id,
                StudyPlanProjectionModel.plan_date: plan_date,
                StudyPlanProjectionModel.plan_created_at: occurred_at,
                StudyPlanProjectionModel.blocks: serialized_blocks,
                StudyPlanProjectionModel.revision: revision,
                StudyPlanProjectionModel.is_deleted: False,
            }
            inserted_id = await session.scalar(
                pg_insert(StudyPlanProjectionModel)
                .values(insert_values)
                .on_conflict_do_nothing(
                    index_elements=[StudyPlanProjectionModel.plan_id]
                )
                .returning(StudyPlanProjectionModel.plan_id)
            )
            if inserted_id is not None:
                initial_deltas: dict[tuple[date, domain.CatalogId], int] = {}
                _accumulate_block_deltas(
                    blocks=serialized_blocks,
                    target_date=plan_date,
                    sign=1,
                    deltas=initial_deltas,
                )
                await self._apply_planned_minute_deltas(
                    session, student_id=student_id, deltas=initial_deltas
                )
                return

            existing = await session.scalar(
                sa.select(StudyPlanProjectionModel)
                .where(StudyPlanProjectionModel.plan_id == plan_id)
                .with_for_update()
            )
            if existing is None:
                return

        if existing.is_deleted or existing.revision >= revision:
            return

        target_date = plan_date or existing.plan_date
        deltas: dict[tuple[date, domain.CatalogId], int] = {}
        _accumulate_block_deltas(
            blocks=existing.blocks or [],
            target_date=existing.plan_date,
            sign=-1,
            deltas=deltas,
        )
        _accumulate_block_deltas(
            blocks=serialized_blocks,
            target_date=target_date,
            sign=1,
            deltas=deltas,
        )

        update_values: dict[Any, Any] = {
            StudyPlanProjectionModel.revision: revision,
            StudyPlanProjectionModel.plan_date: target_date,
            StudyPlanProjectionModel.blocks: serialized_blocks,
            StudyPlanProjectionModel.updated_at: occurred_at,
        }
        await session.execute(
            sa.update(StudyPlanProjectionModel)
            .where(StudyPlanProjectionModel.plan_id == plan_id)
            .values(update_values)
        )
        await self._apply_planned_minute_deltas(
            session, student_id=student_id, deltas=deltas
        )

    async def apply_study_plan_deleted(
        self,
        session: AsyncSession,
        *,
        plan_id: domain.PlanId,
        student_id: domain.UserId,
        creator_id: domain.UserId,
        plan_date: date | None,
        occurred_at: datetime,
    ) -> None:
        existing = await session.scalar(
            sa.select(StudyPlanProjectionModel)
            .where(StudyPlanProjectionModel.plan_id == plan_id)
            .with_for_update()
        )
        if existing is None:
            tombstone_date = plan_date or occurred_at.astimezone(domain.TEHRAN).date()
            tombstone_values: dict[Any, Any] = {
                StudyPlanProjectionModel.plan_id: plan_id,
                StudyPlanProjectionModel.student_id: student_id,
                StudyPlanProjectionModel.creator_id: creator_id,
                StudyPlanProjectionModel.plan_date: tombstone_date,
                StudyPlanProjectionModel.plan_created_at: occurred_at,
                StudyPlanProjectionModel.blocks: [],
                StudyPlanProjectionModel.revision: 0,
                StudyPlanProjectionModel.is_deleted: True,
            }
            inserted_id = await session.scalar(
                pg_insert(StudyPlanProjectionModel)
                .values(tombstone_values)
                .on_conflict_do_nothing(
                    index_elements=[StudyPlanProjectionModel.plan_id]
                )
                .returning(StudyPlanProjectionModel.plan_id)
            )
            if inserted_id is not None:
                return

            existing = await session.scalar(
                sa.select(StudyPlanProjectionModel)
                .where(StudyPlanProjectionModel.plan_id == plan_id)
                .with_for_update()
            )
            if existing is None:
                return

        if existing.is_deleted:
            return

        deltas: dict[tuple[date, domain.CatalogId], int] = {}
        _accumulate_block_deltas(
            blocks=existing.blocks or [],
            target_date=existing.plan_date,
            sign=-1,
            deltas=deltas,
        )
        update_values: dict[Any, Any] = {
            StudyPlanProjectionModel.is_deleted: True,
            StudyPlanProjectionModel.updated_at: occurred_at,
        }
        await session.execute(
            sa.update(StudyPlanProjectionModel)
            .where(StudyPlanProjectionModel.plan_id == plan_id)
            .values(update_values)
        )
        await self._apply_planned_minute_deltas(
            session, student_id=student_id, deltas=deltas
        )

    async def delete_future_counselor_plan_projections(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        counselor_id: domain.UserId,
        cutoff_date: date,
        created_before_or_at: datetime,
    ) -> None:
        update_values: dict[Any, Any] = {
            StudyPlanProjectionModel.is_deleted: True,
            StudyPlanProjectionModel.updated_at: created_before_or_at,
        }
        stmt = (
            sa.update(StudyPlanProjectionModel)
            .where(
                StudyPlanProjectionModel.student_id == student_id,
                StudyPlanProjectionModel.creator_id == counselor_id,
                StudyPlanProjectionModel.creator_id
                != StudyPlanProjectionModel.student_id,
                StudyPlanProjectionModel.plan_date > cutoff_date,
                StudyPlanProjectionModel.plan_created_at <= created_before_or_at,
                StudyPlanProjectionModel.is_deleted.is_(False),
            )
            .values(update_values)
            .returning(
                StudyPlanProjectionModel.plan_date,
                StudyPlanProjectionModel.blocks,
            )
        )
        rows = (await session.execute(stmt)).tuples().all()
        if not rows:
            return

        deltas: dict[tuple[date, domain.CatalogId], int] = {}
        for plan_date, blocks in rows:
            _accumulate_block_deltas(
                blocks=blocks or [],
                target_date=plan_date,
                sign=-1,
                deltas=deltas,
            )
        await self._apply_planned_minute_deltas(
            session, student_id=student_id, deltas=deltas
        )

    async def get_period_telemetry(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        start_date: date,
        end_date: date,
    ) -> list[domain.HabitTelemetrySnapshot]:
        stmt = sa.select(DailyTelemetryModel).where(
            DailyTelemetryModel.student_id == student_id,
            DailyTelemetryModel.date >= start_date,
            DailyTelemetryModel.date <= end_date,
        )
        rows = (await session.execute(stmt)).scalars().all()

        totals_by_catalog: dict[
            domain.CatalogId | None, _CatalogTelemetryTotalsDict
        ] = {}
        daily_reviews_by_catalog: dict[domain.CatalogId | None, dict[date, int]] = {}
        daily_study_by_catalog: dict[domain.CatalogId | None, dict[date, int]] = {}

        for row in rows:
            cat_id = row.catalog_id
            totals = totals_by_catalog.setdefault(
                cat_id,
                {
                    "planned_minutes": 0,
                    "actual_minutes": 0,
                    "unplanned_minutes": 0,
                    "study_minutes": 0,
                    "review_minutes": 0,
                    "video_minutes": 0,
                    "timed_question_minutes": 0,
                    "practice_question_minutes": 0,
                    "educational_question_minutes": 0,
                    "exam_question_minutes": 0,
                    "review_question_minutes": 0,
                    "question_blocks_executed_count": 0,
                },
            )
            totals["planned_minutes"] += row.planned_minutes
            totals["actual_minutes"] += row.actual_minutes
            totals["unplanned_minutes"] += row.unplanned_minutes
            totals["study_minutes"] += row.study_minutes
            totals["review_minutes"] += row.review_minutes
            totals["video_minutes"] += row.video_minutes
            totals["timed_question_minutes"] += row.timed_question_minutes
            totals["practice_question_minutes"] += row.practice_question_minutes
            totals["educational_question_minutes"] += row.educational_question_minutes
            totals["exam_question_minutes"] += row.exam_question_minutes
            totals["review_question_minutes"] += row.review_question_minutes
            totals["question_blocks_executed_count"] += (
                row.question_blocks_executed_count
            )

            day_review = row.review_minutes + row.review_question_minutes
            if day_review > 0:
                daily_reviews_by_catalog.setdefault(cat_id, {})[row.date] = day_review

            day_study = (
                row.study_minutes
                + row.review_minutes
                + row.video_minutes
                + row.timed_question_minutes
                + row.practice_question_minutes
                + row.educational_question_minutes
                + row.exam_question_minutes
                + row.review_question_minutes
            )
            if day_study > 0:
                daily_study_by_catalog.setdefault(cat_id, {})[row.date] = day_study

        return [
            domain.HabitTelemetrySnapshot(
                catalog_id=cat_id,
                planned_minutes=totals["planned_minutes"],
                actual_minutes=totals["actual_minutes"],
                unplanned_minutes=totals["unplanned_minutes"],
                study_minutes=totals["study_minutes"],
                review_minutes=totals["review_minutes"],
                video_minutes=totals["video_minutes"],
                timed_question_minutes=totals["timed_question_minutes"],
                practice_question_minutes=totals["practice_question_minutes"],
                educational_question_minutes=totals["educational_question_minutes"],
                exam_question_minutes=totals["exam_question_minutes"],
                review_question_minutes=totals["review_question_minutes"],
                question_blocks_executed_count=totals["question_blocks_executed_count"],
                daily_review_minutes=daily_reviews_by_catalog.get(cat_id, {}),
                daily_study_minutes=daily_study_by_catalog.get(cat_id, {}),
            )
            for cat_id, totals in totals_by_catalog.items()
        ]

    async def upsert_block_question_result(
        self,
        session: AsyncSession,
        *,
        block_id: domain.PlanBlockId,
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
                    BlockQuestionResultModel.question_mode: question_mode,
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
                    BlockQuestionResultModel.question_mode: question_mode,
                    BlockQuestionResultModel.attempted_count: attempted_count,
                    BlockQuestionResultModel.correct_count: correct_count,
                    BlockQuestionResultModel.wrong_count: wrong_count,
                    BlockQuestionResultModel.unanswered_count: unanswered_count,
                },
            )
        )
        await session.execute(stmt)

    async def get_period_question_block_summaries(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        start_date: date,
        end_date: date,
        habits: Sequence[domain.HabitTelemetrySnapshot],
    ) -> dict[domain.CatalogId, domain.QuestionBlockTelemetrySummary]:
        telemetry_map: dict[domain.CatalogId, tuple[int, int]] = {
            h.catalog_id: (
                h.question_blocks_executed_count,
                h.timed_question_minutes
                + h.practice_question_minutes
                + h.exam_question_minutes,
            )
            for h in habits
            if h.catalog_id is not None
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

        cat_reports: dict[domain.CatalogId, _CatalogBlockReportStatsDict] = {}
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
            r_stats: _CatalogBlockReportStatsDict = cat_reports.get(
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
              AND insight_daily_telemetry.actual_minutes > 0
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
            DailyTelemetryModel.actual_minutes > 0,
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

    async def get_students_period_actual_minutes(
        self,
        session: AsyncSession,
        *,
        student_ids: list[domain.UserId],
        start_date: date,
        end_date: date,
    ) -> dict[domain.UserId, int]:
        if not student_ids:
            empty_map: dict[domain.UserId, int] = {}
            return empty_map

        stmt = (
            sa.select(
                DailyTelemetryModel.student_id,
                sa.func.coalesce(
                    sa.func.sum(DailyTelemetryModel.actual_minutes),
                    0,
                ).label("total_actual_minutes"),
            )
            .where(
                DailyTelemetryModel.student_id.in_(student_ids),
                DailyTelemetryModel.date >= start_date,
                DailyTelemetryModel.date <= end_date,
            )
            .group_by(DailyTelemetryModel.student_id)
        )
        result = await session.execute(stmt)
        result_map: dict[domain.UserId, int] = {
            row[0]: int(row[1] or 0) for row in result.tuples().all()
        }

        return result_map

    async def record_completed_exam(
        self,
        session: AsyncSession,
        *,
        exam_analysis_id: domain.ExamAnalysisId,
        student_id: domain.UserId,
        scheduled_exam_id: domain.ScheduledExamId,
        provider: domain.InsightExamProvider,
        curriculum_id: domain.CurriculumId,
        exam_season_id: domain.ExamSeasonId,
        exam_title: str,
        exam_date: date,
        subjects: list[domain.CompletedExamSubjectDict],
    ) -> None:
        values_dict: dict[Any, Any] = {
            CompletedExamProjectionModel.exam_analysis_id: exam_analysis_id,
            CompletedExamProjectionModel.student_id: student_id,
            CompletedExamProjectionModel.scheduled_exam_id: scheduled_exam_id,
            CompletedExamProjectionModel.provider: provider,
            CompletedExamProjectionModel.curriculum_id: curriculum_id,
            CompletedExamProjectionModel.exam_season_id: exam_season_id,
            CompletedExamProjectionModel.exam_title: exam_title,
            CompletedExamProjectionModel.exam_date: exam_date,
            CompletedExamProjectionModel.subjects: subjects,
        }
        stmt = (
            pg_insert(CompletedExamProjectionModel)
            .values(values_dict)
            .on_conflict_do_update(
                index_elements=[CompletedExamProjectionModel.exam_analysis_id],
                set_={
                    CompletedExamProjectionModel.scheduled_exam_id: scheduled_exam_id,
                    CompletedExamProjectionModel.provider: provider,
                    CompletedExamProjectionModel.curriculum_id: curriculum_id,
                    CompletedExamProjectionModel.exam_season_id: exam_season_id,
                    CompletedExamProjectionModel.exam_title: exam_title,
                    CompletedExamProjectionModel.exam_date: exam_date,
                    CompletedExamProjectionModel.subjects: subjects,
                },
            )
        )
        await session.execute(stmt)

    async def get_completed_providers_for_scheduled_exams(
        self,
        session: AsyncSession,
        *,
        student_id: domain.UserId,
        exam_season_id: domain.ExamSeasonId,
        scheduled_exam_ids: frozenset[domain.ScheduledExamId],
    ) -> frozenset[domain.InsightExamProvider]:
        if not scheduled_exam_ids:
            return frozenset()

        stmt = sa.select(sa.distinct(CompletedExamProjectionModel.provider)).where(
            CompletedExamProjectionModel.student_id == student_id,
            CompletedExamProjectionModel.exam_season_id == exam_season_id,
            CompletedExamProjectionModel.scheduled_exam_id.in_(scheduled_exam_ids),
        )
        rows = (await session.execute(stmt)).scalars().all()
        return frozenset(rows)

    async def get_completed_exam_ids_for_students(
        self,
        session: AsyncSession,
        *,
        student_ids: list[domain.UserId],
        start_date: date,
        end_date: date,
    ) -> dict[domain.UserId, tuple[domain.ExamAnalysisId, ...]]:
        if not student_ids:
            empty_map: dict[domain.UserId, tuple[domain.ExamAnalysisId, ...]] = {}
            return empty_map

        stmt = (
            sa.select(
                CompletedExamProjectionModel.student_id,
                CompletedExamProjectionModel.exam_analysis_id,
            )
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
        rows = (await session.execute(stmt)).tuples().all()

        grouped: dict[domain.UserId, list[domain.ExamAnalysisId]] = {
            s_id: [] for s_id in student_ids
        }
        for student_id, exam_id in rows:
            grouped[student_id].append(exam_id)

        result_map: dict[domain.UserId, tuple[domain.ExamAnalysisId, ...]] = {
            s_id: tuple(ids) for s_id, ids in grouped.items()
        }

        return result_map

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
                scheduled_exam_id=m.scheduled_exam_id,
                provider=m.provider,
                curriculum_id=m.curriculum_id,
                exam_season_id=m.exam_season_id,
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
    ) -> int:
        if not reports:
            return 0

        report_rows: list[dict[Any, Any]] = [
            {
                InsightReportModel.id: r.id,
                InsightReportModel.generation_run_id: r.generation_run_id,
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
            .returning(InsightReportModel.id)
        )
        inserted_ids: set[domain.InsightReportId] = set(
            (await session.execute(stmt)).scalars().all()
        )
        if not inserted_ids:
            return 0

        exam_rows: list[dict[Any, domain.InsightReportId | domain.ExamAnalysisId]] = []
        for r in reports:
            if r.id not in inserted_ids:
                continue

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

        return len(inserted_ids)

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
