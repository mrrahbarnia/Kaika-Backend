import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, time, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.identity.application import ActiveStudentProfileLookup
from src.modules.learning_directory.application import (
    CatalogItemLookup,
    CurriculumLookup,
)

from .. import domain
from ..infra import (
    PostgresInsightRepository,
    StudentPatternRecord,
)
from . import errors, interfaces, models, prompt_builder

logger = logging.getLogger(__name__)


def utc_now() -> datetime:
    return datetime.now(UTC)


class InsightApiService:
    """Application command service handling API operations."""

    def __init__(
        self,
        *,
        repo: PostgresInsightRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        counselor_lookup: CounselorAssignmentLookup,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._counselor_lookup = counselor_lookup
        self._clock = clock or utc_now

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
                await self._repo.cancel_prescriptions_for_report(
                    session, report_id=report.id, at=now
                )

            await self._repo.update_report(session, report=report)

            events = report.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )


class InsightSchedulerService:
    """Application command service handling scheduled batch jobs (cadence drafting & SLA auto-release)."""

    def __init__(
        self,
        *,
        repo: PostgresInsightRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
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
                exam_analysis_ids = tuple(e.exam_analysis_id for e in completed_exams)

                cadence_action = domain.evaluate_student_cadence(
                    exam_analysis_count=len(exam_analysis_ids),
                    has_habit_telemetry=has_habit,
                )

                if cadence_action is domain.StudentCadenceAction.GENERATE_REPORT:
                    # Segment 1: Active with completed exam(s)
                    report = domain.InsightReport.create(
                        id=domain.InsightReportId(uuid7()),
                        student_id=student_id,
                        period_start_date=command.period_start_date,
                        period_end_date=command.period_end_date,
                        exam_analysis_ids=exam_analysis_ids,
                        has_habit_telemetry=has_habit,
                        at=now,
                    )
                    batch_reports.append(report)

                elif cadence_action is domain.StudentCadenceAction.SEND_NUDGE:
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


class InsightWorkerService:
    """Application command service handling background worker synthesis and pattern tracking."""

    def __init__(
        self,
        *,
        repo: PostgresInsightRepository,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        counselor_lookup: CounselorAssignmentLookup,
        synthesizer: interfaces.NarrativeSynthesizer,
        student_lookup: ActiveStudentProfileLookup,
        catalog_lookup: CatalogItemLookup,
        curriculum_lookup: CurriculumLookup,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._counselor_lookup = counselor_lookup
        self._synthesizer = synthesizer
        self._student_lookup = student_lookup
        self._catalog_lookup = catalog_lookup
        self._curriculum_lookup = curriculum_lookup
        self._clock = clock or utc_now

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

    async def prepare_report_signals(
        self,
        report_id: domain.InsightReportId,
        *,
        claim: bool = False,
    ) -> models.PreparedReportSignals:
        now = self._clock()

        # --- Phase 1: Read & Claim Transaction (< 5ms) ---
        async with self._session_maker.begin() as session:
            report = await self._repo.get_by_id(session, id=report_id)
            if report is None:
                raise errors.ReportNotFound()

            if claim:
                report.begin_synthesizing(now)
                await self._repo.update_report(session, report=report)

            # Hydrate completed exams to get their dates and titles for contextual narratives
            exam_records = await self._repo.get_completed_exams_by_ids(
                session, exam_ids=report.exam_analysis_ids
            )
            exam_titles = tuple(e.exam_title for e in exam_records if e.exam_title)

            # Hydrate telemetry snapshots for evaluation
            habits = await self._repo.get_period_telemetry(
                session,
                student_id=report.student_id,
                start_date=report.period_start_date,
                end_date=report.period_end_date,
            )

            question_summaries = await self._repo.get_period_question_block_summaries(
                session,
                student_id=report.student_id,
                start_date=report.period_start_date,
                end_date=report.period_end_date,
            )

            student_profile = await self._student_lookup.get_active_student_profile(
                session, user_id=report.student_id
            )
            if student_profile is None:
                raise errors.StudentProfileNotFound()

            student_name: str = student_profile.first_name

            # Finalize older prescriptions from prior cycles whose observation window has closed
            cutoff_at = datetime.combine(
                report.period_start_date, time.min, tzinfo=domain.TEHRAN
            )
            stale_prescriptions = await self._repo.get_pending_prescriptions_before(
                session, student_id=report.student_id, cutoff_at=cutoff_at
            )
            for p in stale_prescriptions:
                p.evaluate_compliance(cutoff_at)

            await self._repo.update_prescriptions(session, stale_prescriptions)

            existing_patterns = await self._repo.get_patterns_for_student(
                session, student_id=report.student_id
            )
            active_prescriptions = await self._repo.get_active_prescriptions(
                session, student_id=report.student_id
            )
            pat_to_catalog: dict[domain.PatternTrackerId, domain.CatalogId] = {
                p.id: p.catalog_id for p in existing_patterns
            }
            pending_prescriptions_by_catalog: dict[
                domain.CatalogId, list[domain.PrescriptionType]
            ] = {}
            for pr in active_prescriptions:
                p_cat_id = pat_to_catalog.get(pr.pattern_id)
                if p_cat_id is not None:
                    pending_prescriptions_by_catalog.setdefault(p_cat_id, []).append(
                        pr.prescription_type
                    )

            # Hydrate catalog item details for contextual headlines and LLM grounding
            catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {}
            relevant_catalog_ids: set[UUID] = set()
            for exam in exam_records:
                for s in exam.subjects:
                    with suppress(ValueError, TypeError):
                        relevant_catalog_ids.add(UUID(str(s["subject_id"])))

            for h in habits:
                if h.catalog_id is not None:
                    relevant_catalog_ids.add(UUID(str(h.catalog_id)))

            if relevant_catalog_ids:
                details_map = await self._catalog_lookup.get_catalog_details_batch(
                    session, frozenset(relevant_catalog_ids)
                )
                for cid, det in details_map.items():
                    subject_name = det.subject_name or det.name
                    topic_name = (
                        det.name
                        if det.subject_name and det.name != det.subject_name
                        else None
                    )
                    catalog_names[domain.CatalogId(cid)] = (
                        subject_name,
                        topic_name,
                    )

            academic_context = await self._curriculum_lookup.get_academic_context(
                session, curriculum_id=student_profile.curriculum_id
            )
            grade_ordinal = (
                academic_context.grade_ordinal if academic_context is not None else None
            )
            track_code = (
                academic_context.track_code if academic_context is not None else None
            )

        # End of Phase 1 transaction - connection released back to pool!

        # --- Phase 2: Async Signal Evaluation & Section Construction ---
        catalog_snapshots = domain.hydrate_catalog_snapshots(
            (e.exam_title, e.exam_analysis_id, e.subjects, e.exam_date)
            for e in exam_records
        )

        detected_signals = domain.evaluate_signals(
            habits=habits,
            snapshots=catalog_snapshots,
            habit_summaries=question_summaries,
            grade_ordinal=grade_ordinal,
            track_code=track_code,
            catalog_names=catalog_names,
            pending_prescriptions_by_catalog=pending_prescriptions_by_catalog,
        )

        # Curate top signals: Balanced Duo (max 2 superpowers + max 2 bottlenecks)
        curated_signals = domain.curate_top_signals(
            detected_signals,
            max_superpowers=2,
            max_bottlenecks=2,
            grade_ordinal=grade_ordinal,
            track_code=track_code,
            catalog_names=catalog_names,
        )

        pattern_lookup: dict[
            tuple[domain.PatternType, domain.CatalogId], StudentPatternRecord
        ] = {(p.pattern_type, p.catalog_id): p for p in existing_patterns}
        pattern_occurrences: dict[tuple[domain.PatternType, domain.CatalogId], int] = {
            k: p.occurrences_count for k, p in pattern_lookup.items()
        }
        pattern_ids: dict[
            tuple[domain.PatternType, domain.CatalogId], domain.PatternTrackerId
        ] = {k: p.id for k, p in pattern_lookup.items()}

        sections_list = domain.build_report_sections(
            curated_signals,
            pattern_occurrences=pattern_occurrences,
            catalog_names=catalog_names,
        )

        return models.PreparedReportSignals(
            report=report,
            student_name=student_name,
            exam_titles=exam_titles,
            catalog_names=catalog_names,
            detected_signals=detected_signals,
            curated_signals=curated_signals,
            sections=sections_list,
            existing_pattern_occurrences=pattern_occurrences,
            existing_pattern_ids=pattern_ids,
        )

    async def synthesize_report_narrative(
        self,
        command: models.SynthesizeReportNarrativeCommand,
    ) -> None:
        now = self._clock()

        prepared = await self.prepare_report_signals(command.report_id, claim=True)

        # Build prompt and call narrative synthesizer (Zero DB connections held)
        user_prompt = prompt_builder.build_narrative_user_prompt(
            student_name=prepared.student_name,
            period_start=prepared.report.period_start_date,
            period_end=prepared.report.period_end_date,
            sections=tuple(prepared.sections),
            has_habit_telemetry=prepared.report.has_habit_telemetry,
            exam_titles=prepared.exam_titles,
            catalog_names=prepared.catalog_names,
        )
        synth_result = await self._synthesizer.synthesize(
            system_prompt=prompt_builder.SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

        # Update section narratives and assemble structured report payload
        section_narratives: dict[str, str] = {
            s.section_id: s.narrative for s in synth_result.sections
        }
        structured_payload = domain.assemble_structured_report(
            sections=prepared.sections,
            general_narrative=synth_result.general_narrative,
            section_narratives=section_narratives,
            has_habit_telemetry=prepared.report.has_habit_telemetry,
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
            for sec in structured_payload.sections:
                pattern_key = (sec.pattern_type, sec.catalog_id)
                pat_status = (
                    domain.PatternStatus.CONFIRMED
                    if sec.recommendation.confidence_level
                    is domain.ConfidenceLevel.CONFIRMED
                    else domain.PatternStatus.EMERGING
                )
                existing_pat_id = prepared.existing_pattern_ids.get(pattern_key)
                pattern_id = (
                    existing_pat_id
                    if existing_pat_id is not None
                    else domain.PatternTrackerId(uuid7())
                )
                await self._repo.upsert_pattern(
                    session,
                    id=pattern_id,
                    student_id=re_report.student_id,
                    pattern_type=sec.pattern_type,
                    catalog_id=sec.catalog_id,
                    status=pat_status,
                    detected_at=now,
                )

                if sec.recommendation.prescription_type is not None:
                    pending_prescriptions = (
                        await self._repo.get_pending_prescriptions_for_pattern(
                            session, pattern_id=pattern_id
                        )
                    )
                    for pr in pending_prescriptions:
                        pr.evaluate_compliance(now)
                    await self._repo.update_prescriptions(
                        session, pending_prescriptions
                    )
                    await self._repo.add_prescription(
                        session,
                        id=domain.PrescriptionId(uuid7()),
                        student_id=re_report.student_id,
                        pattern_id=pattern_id,
                        report_id=re_report.id,
                        prescription_type=sec.recommendation.prescription_type,
                        target_minutes=sec.recommendation.target_minutes,
                    )

            events = re_report.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )
