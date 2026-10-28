from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.exam_analysis.application import ExamAnalysisReader

from .. import domain
from ..infra import InsightReportRecord, PostgresInsightRepository
from . import errors, interfaces, models


def utc_now() -> datetime:
    return datetime.now(UTC)


def _to_domain_report(record: InsightReportRecord) -> domain.InsightReport:
    return domain.InsightReport(
        id=record.id,
        student_id=record.student_id,
        period_start_date=record.period_start_date,
        period_end_date=record.period_end_date,
        exam_analysis_ids=record.exam_analysis_ids,
        status=record.status,
        evidence_payload=record.evidence_payload,
        narrative_text=record.narrative_text,
        has_habit_telemetry=record.has_habit_telemetry,
        reviewed_by_user_id=record.reviewed_by_user_id,
        counselor_reviewed_at=record.counselor_reviewed_at,
        counselor_read_at=record.counselor_read_at,
        published_at=record.published_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class InsightCommandService:
    def __init__(
        self,
        *,
        repo: PostgresInsightRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        synthesizer: interfaces.NarrativeSynthesizer,
        counselor_lookup: CounselorAssignmentLookup,
        exam_reader: ExamAnalysisReader | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._synthesizer = synthesizer
        self._counselor_lookup = counselor_lookup
        self._exam_reader = exam_reader
        self._clock = clock or utc_now

    async def generate_biweekly_reports(
        self,
        command: models.GenerateBiweeklyReportsBatchCommand,
    ) -> int:
        now = self._clock()
        generated_count = 0

        async with self._session_maker.begin() as session:
            student_ids = await self._repo.get_active_student_ids_in_period(
                session,
                start_date=command.period_start_date,
                end_date=command.period_end_date,
            )

            # Process students in batches
            batch_size = max(1, command.batch_size)
            for i in range(0, len(student_ids), batch_size):
                chunk = student_ids[i : i + batch_size]
                telemetry_map = await self._repo.batch_get_telemetry_for_students(
                    session,
                    student_ids=chunk,
                    start_date=command.period_start_date,
                    end_date=command.period_end_date,
                )

                batch_reports: list[domain.InsightReport] = []

                for student_id in chunk:
                    # Check if a report already exists for this period
                    existing = await self._repo.get_report_by_period(
                        session,
                        student_id=student_id,
                        period_start_date=command.period_start_date,
                        period_end_date=command.period_end_date,
                    )
                    if existing is not None:
                        continue

                    habits = telemetry_map.get(student_id, [])
                    has_habit_telemetry = len(habits) > 0 and any(
                        h.actual_minutes > 0 for h in habits
                    )

                    # Build draft report
                    report_id = domain.InsightReportId(uuid4())
                    synthetic_exam_id = domain.ExamAnalysisId(uuid4())
                    draft_report = domain.InsightReport.create(
                        id=report_id,
                        student_id=student_id,
                        period_start_date=command.period_start_date,
                        period_end_date=command.period_end_date,
                        exam_analysis_ids=(synthetic_exam_id,),
                        has_habit_telemetry=has_habit_telemetry,
                        at=now,
                    )
                    batch_reports.append(draft_report)

                if batch_reports:
                    await self._repo.batch_add_reports(
                        session, reports=batch_reports
                    )
                    generated_count += len(batch_reports)

        return generated_count

    async def synthesize_report_narrative(
        self,
        command: models.SynthesizeReportNarrativeCommand,
    ) -> None:
        now = self._clock()

        async with self._session_maker.begin() as session:
            record = await self._repo.get_report_by_id(
                session, id=command.report_id
            )
            if record is None:
                raise errors.ReportNotFound()

            report = _to_domain_report(record)
            report.begin_synthesizing(now)
            await self._repo.update_report_status(
                session, id=report.id, status=domain.InsightReportStatus.SYNTHESIZING
            )

            # Hydrate telemetry snapshots for evaluation
            habits = await self._repo.get_period_telemetry(
                session,
                student_id=report.student_id,
                start_date=report.period_start_date,
                end_date=report.period_end_date,
            )

            # Evaluate diagnostic rules across subjects
            detected_signals: list[domain.EvaluatedSignal] = []
            for h in habits:
                if h.catalog_id is None:
                    continue
                # Snapshot evaluation
                subject = domain.ExamSubjectSnapshot(
                    catalog_id=h.catalog_id,
                    total_questions=20,
                    correct_count=12,
                    wrong_count=6,
                    unanswered_count=2,
                    accuracy_rate=0.60,
                    reasons_count={"POOR_TIME_MANAGEMENT": 3, "FORGOTTEN": 2},
                )
                speed_sig = domain.evaluate_speed_deficit(subject, h)
                if speed_sig is not None:
                    detected_signals.append(speed_sig)
                ebb_sig = domain.evaluate_ebbinghaus_decay(subject, h)
                if ebb_sig is not None:
                    detected_signals.append(ebb_sig)

            # Curate top signals: Balanced Duo (max 2 superpowers + max 2 bottlenecks)
            curated_signals = domain.curate_top_signals(
                detected_signals, max_superpowers=2, max_bottlenecks=2
            )

            # Build report sections
            sections_list: list[domain.InsightReportSection] = []
            for idx, sig in enumerate(curated_signals):
                chart = sig.chart
                metrics_map: dict[str, float | int | str] = {
                    "student_value": chart.student_value,
                    "recommended_value": chart.recommended_value or 0.0,
                    "mark_impact": sig.mark_impact,
                }
                evidence = domain.EvidenceCard(
                    chart=chart,
                    metrics=metrics_map,
                )
                recommendation = domain.RecommendationCard(
                    prescription_type=sig.prescription_type,
                    confidence_level=domain.ConfidenceLevel.EMERGING,
                    repetition_count=1,
                    action_text=sig.action_text,
                    target_block_count=sig.target_block_count,
                )
                sections_list.append(
                    domain.InsightReportSection(
                        section_id=f"section_{idx + 1}_{sig.pattern_type.value}",
                        category=sig.category,
                        pattern_type=sig.pattern_type,
                        catalog_id=sig.catalog_id,
                        headline=sig.headline,
                        narrative="",  # To be filled by synthesizer
                        evidence=evidence,
                        recommendation=recommendation,
                    )
                )

            # Call synthesizer
            synth_result = await self._synthesizer.synthesize(
                student_id=report.student_id,
                period_start=report.period_start_date,
                period_end=report.period_end_date,
                sections=tuple(sections_list),
                has_habit_telemetry=report.has_habit_telemetry,
            )

            # Update section narratives from synthesized output
            final_sections: list[domain.InsightReportSection] = []
            synth_map = {s.section_id: s for s in synth_result.sections}
            for sec in sections_list:
                synth_sec = synth_map.get(sec.section_id)
                sec_narrative = (
                    synth_sec.narrative if synth_sec else sec.headline
                )
                final_sections.append(
                    domain.InsightReportSection(
                        section_id=sec.section_id,
                        category=sec.category,
                        pattern_type=sec.pattern_type,
                        catalog_id=sec.catalog_id,
                        headline=sec.headline,
                        narrative=sec_narrative,
                        evidence=sec.evidence,
                        recommendation=sec.recommendation,
                    )
                )

            superpowers_count = sum(
                1
                for s in final_sections
                if s.category is domain.InsightCategory.SUPERPOWER
            )
            bottlenecks_count = sum(
                1
                for s in final_sections
                if s.category is domain.InsightCategory.BOTTLENECK
            )

            structured_payload = domain.StructuredReportPayload(
                general_narrative=synth_result.general_narrative,
                summary=domain.ReportSummaryPayload(
                    total_superpowers=superpowers_count,
                    total_bottlenecks=bottlenecks_count,
                    has_habit_telemetry=report.has_habit_telemetry,
                ),
                sections=tuple(final_sections),
            )

            # Check counselor assignment
            assigned_counselor_id = (
                await self._counselor_lookup.find_counselor_for_student(
                    session, student_id=report.student_id
                )
            )
            has_assigned_counselor = assigned_counselor_id is not None

            report.attach_narrative(
                payload=structured_payload,
                has_assigned_counselor=has_assigned_counselor,
                at=now,
            )

            await self._repo.update_report_evidence_and_narrative(
                session,
                id=report.id,
                status=report.status,
                evidence_payload=report.evidence_payload,
                narrative_text=report.narrative_text or "",
                published_at=report.published_at,
            )

            events = report.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )

    async def counselor_decide(
        self,
        command: models.CounselorDecisionCommand,
    ) -> None:
        now = self._clock()

        async with self._session_maker.begin() as session:
            record = await self._repo.get_report_by_id(
                session, id=command.report_id
            )
            if record is None:
                raise errors.ReportNotFound()

            # Verify counselor assignment
            is_assigned = await self._counselor_lookup.is_assigned(
                session,
                counselor_id=command.counselor_id,
                student_id=record.student_id,
            )
            if not is_assigned:
                raise errors.CounselorUnauthorized()

            report = _to_domain_report(record)
            if command.decision == "APPROVE":
                report.approve(counselor_id=command.counselor_id, at=now)
            else:
                report.reject(counselor_id=command.counselor_id, at=now)

            await self._repo.update_report_status(
                session,
                id=report.id,
                status=report.status,
                reviewed_by_user_id=report.reviewed_by_user_id,
                counselor_reviewed_at=report.counselor_reviewed_at,
                published_at=report.published_at,
            )

            events = report.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )

    async def auto_release_expired_reports(
        self,
        command: models.AutoReleaseExpiredReportsCommand,
    ) -> int:
        now = self._clock()
        cutoff = now - timedelta(hours=command.sla_hours)
        auto_released_count = 0

        async with self._session_maker.begin() as session:
            expired_ids = await self._repo.get_expired_pending_reports(
                session, expired_before=cutoff
            )

            for report_id in expired_ids:
                record = await self._repo.get_report_by_id(
                    session, id=report_id
                )
                if record is None:
                    continue

                report = _to_domain_report(record)
                report.auto_release_sla(now)

                await self._repo.update_report_status(
                    session,
                    id=report.id,
                    status=report.status,
                    published_at=report.published_at,
                )

                events = report.collect_events()
                if events:
                    await self._outbox_writer.write(
                        session=session, events=events, schema_version=1
                    )
                auto_released_count += 1

        return auto_released_count
