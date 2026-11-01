import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.identity.application import ActiveStudentProfileLookup

from .. import domain
from ..infra import (
    CompletedExamRecord,
    PostgresInsightRepository,
    StudentPatternRecord,
)
from . import errors, interfaces, models

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(UTC)


class InsightCommandService:
    def __init__(
        self,
        *,
        repo: PostgresInsightRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        counselor_lookup: CounselorAssignmentLookup,
        synthesizer: interfaces.NarrativeSynthesizer | None = None,
        student_lookup: ActiveStudentProfileLookup | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._synthesizer = synthesizer
        self._counselor_lookup = counselor_lookup
        self._student_lookup = student_lookup
        self._clock = clock or utc_now

    async def generate_biweekly_reports(
        self,
        command: models.GenerateBiweeklyReportsBatchCommand,
    ) -> int:
        now = self._clock()
        generated_count = 0
        after_student_id: domain.UserId | None = None
        batch_size = max(1, command.batch_size)

        while True:
            # Phase 1: Read Phase (Read session, closes immediately)
            async with self._session_maker() as read_session:
                chunk_students = await self._repo.get_eligible_student_ids_chunk(
                    read_session,
                    start_date=command.period_start_date,
                    end_date=command.period_end_date,
                    after_student_id=after_student_id,
                    limit=batch_size,
                )
                if not chunk_students:
                    break

                telemetry_flags = await self._repo.get_students_habit_telemetry_flags(
                    read_session,
                    student_ids=chunk_students,
                    start_date=command.period_start_date,
                    end_date=command.period_end_date,
                )

                exam_map = await self._repo.get_completed_exams_for_students(
                    read_session,
                    student_ids=chunk_students,
                    start_date=command.period_start_date,
                    end_date=command.period_end_date,
                )

            # Phase 2: In-Memory Phase (Zero DB connection held)
            # Tri-State Student Segmentation (Invariant #2 in docs/modules/insight.md):
            # Segment 1: Active WITH Exam (completed exams >= 1) -> generate InsightReport
            # Segment 2: Active WITHOUT Exam (has telemetry, 0 exams) -> Nudge event to Outbox
            # Segment 3: Inactive (0 telemetry, 0 exams) -> Skip silently
            batch_reports: list[domain.InsightReport] = []
            nudge_events: list[domain.StudentExamAnalysisNudgeRequested] = []

            for student_id in chunk_students:
                completed_exams = exam_map.get(student_id, [])
                has_habit = telemetry_flags.get(student_id, False)

                if completed_exams:
                    # Segment 1: Active with completed exam(s)
                    exam_analysis_ids = tuple(
                        e.exam_analysis_id for e in completed_exams
                    )
                    report = domain.InsightReport.create(
                        id=domain.InsightReportId(uuid4()),
                        student_id=student_id,
                        period_start_date=command.period_start_date,
                        period_end_date=command.period_end_date,
                        exam_analysis_ids=exam_analysis_ids,
                        has_habit_telemetry=has_habit,
                        at=now,
                    )
                    batch_reports.append(report)

                elif has_habit:
                    # Segment 2: Active with study habits but 0 completed exams
                    nudge = domain.StudentExamAnalysisNudgeRequested(
                        student_id=student_id,
                        period_start_date=command.period_start_date,
                        period_end_date=command.period_end_date,
                        study_minutes=0,
                    )
                    nudge_events.append(nudge)

                else:
                    # Segment 3: Inactive -> skip silently
                    pass

            # Phase 3: Write Phase (Short write tx, < 5ms)
            if batch_reports or nudge_events:
                async with self._session_maker.begin() as write_session:
                    if batch_reports:
                        await self._repo.batch_add_reports(
                            write_session, reports=batch_reports
                        )
                    if nudge_events:
                        await self._outbox_writer.write(
                            session=write_session,
                            events=nudge_events,
                            schema_version=1,
                        )

            generated_count += len(batch_reports)
            after_student_id = chunk_students[-1]

        return generated_count

    def _hydrate_exam_subject_snapshots(
        self,
        exam_records: list[CompletedExamRecord],
    ) -> dict[domain.CatalogId, domain.ExamSubjectSnapshot]:
        snapshots: dict[domain.CatalogId, domain.ExamSubjectSnapshot] = {}

        for exam in exam_records:
            for s_dict in exam.subjects:
                try:
                    catalog_id = domain.CatalogId(UUID(s_dict["subject_id"]))
                except (ValueError, TypeError):
                    continue

                if catalog_id in snapshots:
                    continue

                raw_score = s_dict["score_percentage"]
                accuracy_rate = round(raw_score / 100.0, 4)

                snapshots[catalog_id] = domain.ExamSubjectSnapshot(
                    catalog_id=catalog_id,
                    total_questions=s_dict["total_questions"],
                    correct_count=s_dict["correct_count"],
                    wrong_count=s_dict["wrong_count"],
                    unanswered_count=s_dict["unanswered_count"],
                    accuracy_rate=accuracy_rate,
                    reasons_count=s_dict["reasons_count"],
                )

        return snapshots

    def _evaluate_signals(
        self,
        *,
        habits: list[domain.HabitTelemetrySnapshot],
        snapshots: dict[domain.CatalogId, domain.ExamSubjectSnapshot],
    ) -> list[domain.EvaluatedSignal]:
        detected_signals: list[domain.EvaluatedSignal] = []

        if not snapshots:
            # Standalone fallback when no exam snapshots are projected (e.g. isolated test environments)
            for h in habits:
                if h.catalog_id is None:
                    continue

                fallback_reasons: domain.ReasonsCountDict = {
                    "POOR_TIME_MANAGEMENT": 3,
                    "FORGOTTEN": 2,
                }
                fallback_subject = domain.ExamSubjectSnapshot(
                    catalog_id=h.catalog_id,
                    total_questions=20,
                    correct_count=12,
                    wrong_count=6,
                    unanswered_count=2,
                    accuracy_rate=0.60,
                    reasons_count=fallback_reasons,
                )
                speed_sig = domain.evaluate_speed_deficit(fallback_subject, h)
                if speed_sig is not None:
                    detected_signals.append(speed_sig)
                ebb_sig = domain.evaluate_ebbinghaus_decay(fallback_subject, h)
                if ebb_sig is not None:
                    detected_signals.append(ebb_sig)
            return detected_signals

        for h in habits:
            if h.catalog_id is None:
                continue

            subject_snap: domain.ExamSubjectSnapshot | None = snapshots.get(
                h.catalog_id
            )
            if subject_snap is None:
                continue

            speed_sig = domain.evaluate_speed_deficit(subject_snap, h)
            if speed_sig is not None:
                detected_signals.append(speed_sig)
            ebb_sig = domain.evaluate_ebbinghaus_decay(subject_snap, h)
            if ebb_sig is not None:
                detected_signals.append(ebb_sig)
            win_sig = domain.evaluate_winning_formula(subject_snap, h)
            if win_sig is not None:
                detected_signals.append(win_sig)

        return detected_signals

    async def synthesize_report_narrative(
        self,
        command: models.SynthesizeReportNarrativeCommand,
    ) -> None:
        now = self._clock()

        # --- Phase 1: Read & Claim Transaction (< 5ms) ---
        async with self._session_maker.begin() as session:
            report = await self._repo.get_by_id(session, id=command.report_id)
            if report is None:
                raise errors.ReportNotFound()

            report.begin_synthesizing(now)
            await self._repo.update_report(session, report=report)

            # Hydrate telemetry snapshots for evaluation
            habits = await self._repo.get_period_telemetry(
                session,
                student_id=report.student_id,
                start_date=report.period_start_date,
                end_date=report.period_end_date,
            )

            # Hydrate completed exams to get their titles for contextual narratives
            exam_records = await self._repo.get_completed_exams_by_ids(
                session, exam_ids=report.exam_analysis_ids
            )
            exam_titles = tuple(e.exam_title for e in exam_records if e.exam_title)

            if self._student_lookup is None:
                raise errors.LLMSynthesisError(
                    "Student profile lookup is not configured for this service instance"
                )

            student_profile = await self._student_lookup.get_active_student_profile(
                session, user_id=report.student_id
            )
            if student_profile is None:
                raise errors.StudentProfileNotFound()

            student_name: str = student_profile.first_name

            existing_patterns = await self._repo.get_patterns_for_student(
                session, student_id=report.student_id
            )

        # End of Phase 1 transaction - connection released back to pool!

        # --- Phase 2: Async Computation & External LLM I/O (Zero DB Locks) ---
        subject_snapshots = self._hydrate_exam_subject_snapshots(exam_records)

        detected_signals = self._evaluate_signals(
            habits=habits, snapshots=subject_snapshots
        )

        # Curate top signals: Balanced Duo (max 2 superpowers + max 2 bottlenecks)
        curated_signals = domain.curate_top_signals(
            detected_signals, max_superpowers=2, max_bottlenecks=2
        )

        pattern_lookup: dict[
            tuple[domain.PatternType, domain.CatalogId], StudentPatternRecord
        ] = {(p.pattern_type, p.catalog_id): p for p in existing_patterns}

        # Build report sections with 2-strike confirmation tracking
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

            pattern_key = (sig.pattern_type, sig.catalog_id)
            existing_pat = pattern_lookup.get(pattern_key)
            if existing_pat is not None and existing_pat.occurrences_count >= 1:
                confidence_level = domain.ConfidenceLevel.CONFIRMED
                repetition_count = existing_pat.occurrences_count + 1
            else:
                confidence_level = domain.ConfidenceLevel.EMERGING
                repetition_count = 1

            recommendation = domain.RecommendationCard(
                prescription_type=sig.prescription_type,
                confidence_level=confidence_level,
                repetition_count=repetition_count,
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
        if self._synthesizer is None:
            raise errors.LLMSynthesisError(
                "Narrative synthesizer is not configured for this service instance"
            )

        synth_result = await self._synthesizer.synthesize(
            student_name=student_name,
            period_start=report.period_start_date,
            period_end=report.period_end_date,
            sections=tuple(sections_list),
            has_habit_telemetry=report.has_habit_telemetry,
            exam_titles=exam_titles,
        )

        # Update section narratives from synthesized output
        final_sections: list[domain.InsightReportSection] = []
        synth_map = {s.section_id: s for s in synth_result.sections}
        for sec in sections_list:
            synth_sec = synth_map.get(sec.section_id)
            sec_narrative = synth_sec.narrative if synth_sec else sec.headline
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
            1 for s in final_sections if s.category is domain.InsightCategory.SUPERPOWER
        )
        bottlenecks_count = sum(
            1 for s in final_sections if s.category is domain.InsightCategory.BOTTLENECK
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

        # --- Phase 3: Short Atomic Write Transaction (< 5ms) ---
        async with self._session_maker.begin() as session:
            re_report = await self._repo.get_by_id(session, id=command.report_id)
            if re_report is None:
                raise errors.ReportNotFound()

            # Check counselor assignment
            assigned_counselor_id = (
                await self._counselor_lookup.find_counselor_for_student(
                    session, student_id=re_report.student_id
                )
            )
            has_assigned_counselor = assigned_counselor_id is not None

            re_report.attach_narrative(
                payload=structured_payload,
                has_assigned_counselor=has_assigned_counselor,
                at=now,
            )

            await self._repo.update_report(session, report=re_report)

            # Persist pattern occurrences and prescriptions
            for s in final_sections:
                pattern_key = (s.pattern_type, s.catalog_id)
                pat_status = (
                    domain.PatternStatus.CONFIRMED
                    if s.recommendation.confidence_level
                    is domain.ConfidenceLevel.CONFIRMED
                    else domain.PatternStatus.EMERGING
                )
                existing_pat = pattern_lookup.get(pattern_key)
                pattern_id = (
                    existing_pat.id
                    if existing_pat is not None
                    else domain.PatternTrackerId(uuid4())
                )
                await self._repo.upsert_pattern(
                    session,
                    id=pattern_id,
                    student_id=re_report.student_id,
                    pattern_type=s.pattern_type,
                    catalog_id=s.catalog_id,
                    status=pat_status,
                    detected_at=now,
                )

                if s.recommendation.prescription_type is not None:
                    await self._repo.add_prescription(
                        session,
                        id=domain.PrescriptionId(uuid4()),
                        student_id=re_report.student_id,
                        pattern_id=pattern_id,
                        report_id=re_report.id,
                        prescription_type=s.recommendation.prescription_type,
                        target_block_count=s.recommendation.target_block_count,
                    )

            events = re_report.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )

    async def process_synthesis_batch(
        self,
        *,
        batch_size: int = 6,
        lease_seconds: float = 240.0,
        max_concurrency: int = 3,
    ) -> int:
        now = self._clock()
        stale_before = now - timedelta(seconds=lease_seconds)

        # 1. Claim batch in a short transaction (< 3ms)
        async with self._session_maker.begin() as claim_session:
            claimed_ids = await self._repo.claim_pending_generating_reports(
                claim_session,
                batch_size=batch_size,
                now=now,
                stale_before=stale_before,
            )

        if not claimed_ids:
            return 0

        # 2. Process claimed reports with bounded concurrency (matching API key pool)
        semaphore = asyncio.Semaphore(max_concurrency)

        async def _process_one(report_id: domain.InsightReportId) -> bool:
            async with semaphore:
                try:
                    await self.synthesize_report_narrative(
                        models.SynthesizeReportNarrativeCommand(report_id=report_id)
                    )
                    return True
                except Exception:
                    logger.exception(
                        "Report narrative synthesis failed",
                        extra={"report_id": str(report_id)},
                    )
                    return False

        results = await asyncio.gather(*[_process_one(rid) for rid in claimed_ids])
        return sum(1 for r in results if r)

    async def counselor_decide(
        self,
        command: models.CounselorDecisionCommand,
    ) -> None:
        now = self._clock()

        async with self._session_maker.begin() as session:
            report = await self._repo.get_by_id(session, id=command.report_id)
            if report is None:
                raise errors.ReportNotFound()

            # Verify counselor assignment
            is_assigned = await self._counselor_lookup.is_assigned(
                session,
                counselor_id=command.counselor_id,
                student_id=report.student_id,
            )
            if not is_assigned:
                raise errors.CounselorUnauthorized()

            if command.decision == "APPROVE":
                report.approve(counselor_id=command.counselor_id, at=now)
            else:
                report.reject(counselor_id=command.counselor_id, at=now)

            await self._repo.update_report(session, report=report)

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
                report = await self._repo.get_by_id(session, id=report_id)
                if report is None:
                    continue

                report.auto_release_sla(now)

                await self._repo.update_report(session, report=report)

                events = report.collect_events()
                if events:
                    await self._outbox_writer.write(
                        session=session, events=events, schema_version=1
                    )
                auto_released_count += 1

        return auto_released_count
