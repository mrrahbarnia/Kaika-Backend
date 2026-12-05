import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.exam_analysis.application import ScheduledExamScheduleLookup
from src.modules.identity.application import ActiveStudentProfileLookup
from src.modules.learning_directory.application import (
    CatalogItemLookup,
    CurriculumLookup,
)
from src.shared.const import DBLock

from .. import domain
from ..infra import PostgresInsightRepository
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

    async def request_period_generation(
        self,
        command: models.RequestPeriodGenerationCommand,
    ) -> models.InsightGenerationRunView:
        if not command.is_platform_admin:
            raise errors.InsightAdminAccessDenied()

        now = self._clock()
        run = domain.InsightGenerationRun.request(
            id=domain.GenerationRunId(uuid7()),
            period_start_date=command.period_start_date,
            period_end_date=command.period_end_date,
            requested_by_user_id=command.requested_by_user_id,
            at=now,
        )

        async with self._session_maker.begin() as session:
            await self._repo.add_generation_run(session, run=run)
            events = run.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )

        return models.InsightGenerationRunView(
            id=run.id,
            period_start_date=run.period_start_date,
            period_end_date=run.period_end_date,
            requested_by_user_id=run.requested_by_user_id,
            status=run.status,
            last_processed_student_id=run.last_processed_student_id,
            reports_created_count=run.reports_created_count,
            nudges_emitted_count=run.nudges_emitted_count,
            error_message=run.error_message,
            started_at=run.started_at,
            completed_at=run.completed_at,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )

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
    """Application command service handling generation batch execution & SLA auto-release."""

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

    async def execute_generation_run(
        self,
        *,
        run_id: domain.GenerationRunId,
        batch_size: int = 50,
    ) -> int:
        """
        Executes or resumes an admin-triggered Insight generation run chunk by chunk.

        Commits each chunk's InsightReports, Segment 2 nudges, and `last_processed_student_id`
        cursor in one short atomic transaction so mid-batch worker crashes resume cleanly
        without emitting duplicate Segment 2 nudges.
        """
        async with self._session_maker.begin() as session:
            run = await self._repo.get_generation_run_by_id(session, id=run_id)
            if run is None:
                logger.warning(
                    "Insight generation run not found",
                    extra={"run_id": str(run_id)},
                )
                return 0

            if run.status in (
                domain.GenerationRunStatus.COMPLETED,
                domain.GenerationRunStatus.FAILED,
            ):
                return run.reports_created_count

            if run.status is domain.GenerationRunStatus.PENDING:
                run.mark_running(self._clock())
                await self._repo.update_generation_run(session, run=run)

            period_start = run.period_start_date
            period_end = run.period_end_date
            after_student_id: domain.UserId | None = run.last_processed_student_id

        effective_batch_size = max(1, batch_size)

        try:
            while True:
                # Phase 1: Read Phase (Read session, closes immediately)
                async with self._session_maker() as read_session:
                    chunk_students = await self._repo.get_eligible_student_ids_chunk(
                        read_session,
                        start_date=period_start,
                        end_date=period_end,
                        after_student_id=after_student_id,
                        limit=effective_batch_size,
                    )
                    if not chunk_students:
                        break

                    actual_minutes_map = (
                        await self._repo.get_students_period_actual_minutes(
                            read_session,
                            student_ids=chunk_students,
                            start_date=period_start,
                            end_date=period_end,
                        )
                    )

                    exam_ids_map = await self._repo.get_completed_exam_ids_for_students(
                        read_session,
                        student_ids=chunk_students,
                        start_date=period_start,
                        end_date=period_end,
                    )

                # Phase 2: In-Memory Phase (Zero DB connection held)
                now = self._clock()
                batch_reports: list[domain.InsightReport] = []
                nudge_events: list[domain.StudentExamAnalysisNudgeRequested] = []

                for student_id in chunk_students:
                    exam_analysis_ids = exam_ids_map.get(student_id, ())
                    study_minutes = actual_minutes_map.get(student_id, 0)
                    has_habit = study_minutes > 0

                    cadence_action = domain.evaluate_student_cadence(
                        exam_analysis_count=len(exam_analysis_ids),
                        has_habit_telemetry=has_habit,
                    )

                    if cadence_action is domain.StudentCadenceAction.GENERATE_REPORT:
                        report = domain.InsightReport.create(
                            id=domain.InsightReportId(uuid7()),
                            generation_run_id=run_id,
                            student_id=student_id,
                            period_start_date=period_start,
                            period_end_date=period_end,
                            exam_analysis_ids=exam_analysis_ids,
                            has_habit_telemetry=has_habit,
                            at=now,
                        )
                        batch_reports.append(report)

                    elif cadence_action is domain.StudentCadenceAction.SEND_NUDGE:
                        nudge = domain.StudentExamAnalysisNudgeRequested(
                            student_id=student_id,
                            period_start_date=period_start,
                            period_end_date=period_end,
                            study_minutes=study_minutes,
                        )
                        nudge_events.append(nudge)

                # Phase 3: Atomic chunk write tx (reports + nudges + chunk cursor)
                last_student_in_chunk = chunk_students[-1]
                async with self._session_maker.begin() as write_session:
                    inserted_count = 0
                    if batch_reports:
                        inserted_count = await self._repo.batch_add_reports(
                            write_session, reports=batch_reports
                        )
                    if nudge_events:
                        await self._outbox_writer.write(
                            session=write_session,
                            events=nudge_events,
                            schema_version=1,
                        )
                    await self._repo.advance_generation_run_progress(
                        write_session,
                        run_id=run_id,
                        last_processed_student_id=last_student_in_chunk,
                        reports_created_delta=inserted_count,
                        nudges_emitted_delta=len(nudge_events),
                        updated_at=now,
                    )

                after_student_id = last_student_in_chunk

            async with self._session_maker.begin() as session:
                final_run = await self._repo.get_generation_run_by_id(
                    session, id=run_id
                )
                if final_run is None:
                    return 0

                final_run.mark_completed(self._clock())
                await self._repo.update_generation_run(session, run=final_run)
                return final_run.reports_created_count

        except Exception as exc:
            async with self._session_maker.begin() as fail_session:
                failed_run = await self._repo.get_generation_run_by_id(
                    fail_session, id=run_id
                )
                if failed_run is not None:
                    failed_run.mark_failed(
                        error_message=str(exc) or exc.__class__.__name__,
                        at=self._clock(),
                    )
                    await self._repo.update_generation_run(fail_session, run=failed_run)

            raise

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
        schedule_lookup: ScheduledExamScheduleLookup,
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
        self._schedule_lookup = schedule_lookup
        self._clock = clock or utc_now

    async def process_synthesis_batch(
        self,
        *,
        batch_size: int,
        lease_seconds: float,
        max_concurrency: int,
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
                db_lock=DBLock(is_active=True, timeout_second=2, skip_locked=True),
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
    ) -> models.PreparedReportSignals:
        now = self._clock()

        # --- Phase 1: Read & Ledger Clinical Evaluation Transaction ---
        async with self._session_maker.begin() as session:
            report = await self._repo.get_by_id(session, id=report_id)
            if report is None:
                raise errors.ReportNotFound()

            exam_records = await self._repo.get_completed_exams_by_ids(
                session, exam_ids=report.exam_analysis_ids
            )
            exam_titles = tuple(e.exam_title for e in exam_records if e.exam_title)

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
                habits=habits,
            )

            student_profile = await self._student_lookup.get_active_student_profile(
                session, user_id=report.student_id
            )
            if student_profile is None:
                raise errors.StudentProfileNotFound()

            student_name: str = student_profile.first_name

            # Load patterns and prescriptions for the student with only PENDING prescription compliance status "OR" PENDING prescription outcome status.
            ledger = await self._repo.get_habit_ledger(
                session, student_id=report.student_id
            )

            # Build initial relevant catalog IDs & tested catalog IDs (SUBJECT + SECTION)
            relevant_catalog_ids: set[UUID] = set()
            tested_catalog_ids_set: set[domain.CatalogId] = set()
            section_to_subject: dict[domain.CatalogId, domain.CatalogId] = {}

            for exam in exam_records:
                for s in exam.subjects:
                    try:
                        subj_uuid = UUID(str(s["subject_id"]))
                    except (ValueError, TypeError):
                        continue

                    subj_id = domain.CatalogId(subj_uuid)
                    relevant_catalog_ids.add(subj_uuid)
                    tested_catalog_ids_set.add(subj_id)
                    section_to_subject[subj_id] = subj_id

                    for raw_sid in s["tested_section_ids"]:
                        try:
                            sec_uuid = UUID(str(raw_sid))
                        except (ValueError, TypeError):
                            continue

                        sec_id = domain.CatalogId(sec_uuid)
                        relevant_catalog_ids.add(sec_uuid)
                        tested_catalog_ids_set.add(sec_id)
                        section_to_subject[sec_id] = subj_id

                    for sec in s["sections"]:
                        try:
                            sec_uuid = UUID(str(sec["section_id"]))
                        except (ValueError, TypeError):
                            continue

                        sec_id = domain.CatalogId(sec_uuid)
                        relevant_catalog_ids.add(sec_uuid)
                        tested_catalog_ids_set.add(sec_id)
                        section_to_subject[sec_id] = subj_id

            for h in habits:
                if h.catalog_id is not None:
                    relevant_catalog_ids.add(UUID(str(h.catalog_id)))

            for pat in ledger.patterns.values():
                relevant_catalog_ids.add(UUID(str(pat.catalog_id)))
                relevant_catalog_ids.add(UUID(str(pat.subject_id)))
                section_to_subject.setdefault(pat.catalog_id, pat.subject_id)

            # Query 48h pre-exam review telemetry across all catalogs for pending anchor prescriptions
            has_pending_anchor = any(
                p.prescription_type is domain.PrescriptionType.ANCHOR_PRE_EXAM_REVIEW
                and p.compliance_status is domain.ComplianceStatus.PENDING
                for p in ledger.prescriptions
            )

            exam_dates = tuple(e.exam_date for e in exam_records)
            raw_anchor_review_by_date: dict[date, dict[domain.CatalogId, int]] = {}
            if has_pending_anchor and exam_dates:
                raw_anchor_review_by_date = (
                    await self._repo.get_pre_exam_review_minutes_by_date_map(
                        session,
                        student_id=report.student_id,
                        exam_dates=exam_dates,
                        window_days=domain.PRE_EXAM_REVIEW_WINDOW_DAYS,
                    )
                )
                for date_cat_map in raw_anchor_review_by_date.values():
                    for cid in date_cat_map:
                        relevant_catalog_ids.add(UUID(str(cid)))

            # Infer active exam provider(s) & fetch upcoming scheduled exam syllabi
            upcoming_exams_lists: dict[domain.CatalogId, list[str]] = {}

            if exam_records:
                latest_exam = max(
                    exam_records,
                    key=lambda e: (e.exam_date, str(e.exam_analysis_id)),
                )
                # TODO: exam_records are only exams which the student passed for this specefic report which we are working on, Maybe admin users trigger generating reports just after 4 days and student only have one exam in that period, But typically the student attends on both maze and ghalamchi.
                current_providers: frozenset[domain.InsightExamProvider] = frozenset(
                    e.provider for e in exam_records
                )
                current_provider_values: frozenset[str] = frozenset(
                    provider.value for provider in current_providers
                )
                # Fetch each provider's last N scheduled exams (by count, not days) to
                # keep active providers across short periods or schedule breaks, while
                # dropping a provider once the student misses N consecutive exams.
                recent_scheduled_by_provider = await self._schedule_lookup.get_recent_scheduled_exam_ids_per_provider(
                    session,
                    curriculum_id=UUID(str(latest_exam.curriculum_id)),
                    exam_season_id=UUID(str(latest_exam.exam_season_id)),
                    up_to_date=report.period_end_date,
                    limit_per_provider=domain.ACTIVE_PROVIDER_RECENT_EXAMS_LOOKBACK,
                )
                # Only check recent exams of providers not already in this report;
                # empty when all providers are already known, skipping the DB query.
                candidate_scheduled_exam_ids: frozenset[domain.ScheduledExamId] = (
                    frozenset(
                        domain.ScheduledExamId(sched_id)
                        for provider_value, sched_ids in recent_scheduled_by_provider.items()
                        if provider_value not in current_provider_values
                        for sched_id in sched_ids
                    )
                )
                recent_providers: frozenset[domain.InsightExamProvider] = frozenset()
                if candidate_scheduled_exam_ids:
                    recent_providers = (
                        await self._repo.get_completed_providers_for_scheduled_exams(
                            session,
                            student_id=report.student_id,
                            exam_season_id=latest_exam.exam_season_id,
                            scheduled_exam_ids=candidate_scheduled_exam_ids,
                        )
                    )
                active_providers: frozenset[domain.InsightExamProvider] = (
                    current_providers | recent_providers
                )
                upcoming_syllabi = await self._schedule_lookup.get_next_scheduled_exams(
                    session,
                    curriculum_id=UUID(str(latest_exam.curriculum_id)),
                    exam_season_id=UUID(str(latest_exam.exam_season_id)),
                    providers=frozenset(p.value for p in active_providers),
                    after_date=report.period_end_date,
                )
                for syllabus in sorted(
                    upcoming_syllabi,
                    key=lambda sy: (sy.exam_date, sy.provider),
                ):
                    for raw_subj_id, raw_sec_ids in syllabus.subject_sections.items():
                        subj_id = domain.CatalogId(raw_subj_id)
                        relevant_catalog_ids.add(raw_subj_id)
                        section_to_subject.setdefault(subj_id, subj_id)
                        for raw_sec_id in raw_sec_ids:
                            sec_id = domain.CatalogId(raw_sec_id)
                            relevant_catalog_ids.add(raw_sec_id)
                            section_to_subject.setdefault(sec_id, subj_id)
                            titles_for_sec = upcoming_exams_lists.setdefault(sec_id, [])
                            if syllabus.title not in titles_for_sec:
                                titles_for_sec.append(syllabus.title)

            upcoming_context = domain.UpcomingExamContext(
                upcoming_exams_by_section={
                    sec_id: tuple(titles)
                    for sec_id, titles in upcoming_exams_lists.items()
                },
            )

            # Hydrate catalog item details (names & authoritative root subject_id)
            catalog_names: dict[domain.CatalogId, tuple[str, str | None]] = {}
            if relevant_catalog_ids:
                details_map = await self._catalog_lookup.get_catalog_details_batch(
                    session, frozenset(relevant_catalog_ids)
                )
                for raw_cid, det in details_map.items():
                    domain_cid = domain.CatalogId(raw_cid)
                    domain_subj_id = domain.CatalogId(det.subject_id)
                    section_to_subject[domain_cid] = domain_subj_id
                    subject_name = det.subject_name or det.name
                    topic_name = (
                        det.name
                        if det.subject_name and det.name != det.subject_name
                        else None
                    )
                    catalog_names[domain_cid] = (subject_name, topic_name)

            # Roll up SECTION pre-exam review minutes to parent SUBJECTs for anchor compliance
            anchor_review_by_date = domain.rollup_date_catalog_minutes_to_subjects(
                raw_anchor_review_by_date, section_to_subject
            )

            # 1) Evaluate period clinical outcomes FIRST (records idempotent anchor progress,
            #    finalizes compliance, and closes outcomes for every prescription with an
            #    eligible post-creation exam in this period).
            current_exams_batches = [(e.exam_date, e.subjects) for e in exam_records]
            outcomes_evaluated = domain.apply_period_clinical_outcomes(
                # Ledger passed with only PENDING prescription compliance status "OR" PENDING prescription outcome status.
                ledger=ledger,
                current_exams=current_exams_batches,
                anchor_review_minutes_by_date=anchor_review_by_date,
                evaluated_at=now,
            )

            # 2) Close expired untested SUBJECT prescriptions (fixed 30d calendar horizon for
            #    ANCHOR_PRE_EXAM_REVIEW; period_start cutoff for others) and defer untested SECTIONs.
            cutoff_at = datetime.combine(
                report.period_start_date, time.min, tzinfo=domain.TEHRAN
            )
            stale_prescriptions = ledger.close_expired_prescriptions_before(
                cutoff_at=cutoff_at,
                evaluated_at=now,
                tested_catalog_ids=frozenset(tested_catalog_ids_set),
            )

            if stale_prescriptions or outcomes_evaluated:
                # TODO - What if the prepare report signal function calls two times?
                await self._repo.save_habit_ledger(session, ledger=ledger)

            academic_context = await self._curriculum_lookup.get_academic_context(
                curriculum_id=student_profile.curriculum_id
            )
            grade_ordinal = (
                academic_context.grade_ordinal if academic_context is not None else None
            )
            track_code = (
                academic_context.track_code if academic_context is not None else None
            )

        # End of Phase 1 transaction - connection released back to pool!

        # --- Phase 2: Pure Domain Dual-Track Signal Evaluation ---
        exam_tuples = tuple(
            (e.exam_title, e.exam_analysis_id, e.subjects, e.exam_date)
            for e in exam_records
        )

        # 1. Roll up leaf SECTION telemetry into parent SUBJECT snapshots for Track 1 & Mastery
        subject_habits, subject_summaries = domain.rollup_telemetry_to_subjects(
            habits, question_summaries, section_to_subject
        )

        # 2. Calculate parent SUBJECT scores & detect Sustained Mastery (>= 80%)
        period_days = report.period_days
        subject_scores = domain.calculate_period_subject_scores(exam_tuples)
        mastery_sections_map = domain.detect_sustained_mastery_subjects(
            subject_scores,
            catalog_names=catalog_names,
            habits=subject_habits,
            habit_summaries=subject_summaries,
            period_days=period_days,
        )
        mastery_subject_ids = set(mastery_sections_map.keys())
        suppressed_catalogs: set[domain.CatalogId] = {
            cat_id
            for cat_id, parent_id in section_to_subject.items()
            if parent_id in mastery_subject_ids
        }
        suppressed_catalogs.update(mastery_subject_ids)

        # 3. Resolve stateful prescription follow-ups (Milestones & Unresolved Continuity Locks)
        curr_stats = domain.aggregate_catalog_exam_stats(
            [e.subjects for e in exam_records]
        )
        prescription_follow_ups = domain.resolve_prescription_follow_ups(
            ledger,
            catalog_names=catalog_names,
            current_stats=curr_stats,
        )

        active_patterns_by_catalog: dict[domain.CatalogId, domain.PatternType] = {
            p.catalog_id: p.pattern_type
            for p in ledger.patterns.values()
            if p.status is not domain.PatternStatus.RESOLVED
        }
        pattern_occurrences: dict[tuple[domain.PatternType, domain.CatalogId], int] = {
            k: p.occurrences_count for k, p in ledger.patterns.items()
        }

        # 4. Track 1: SUBJECT-level Habit Detection (using rolled-up SECTION -> SUBJECT telemetry)
        subject_snapshots = domain.hydrate_subject_snapshots(exam_tuples)
        detected_subject_signals = domain.detect_pattern_signals(
            habits=subject_habits,
            snapshots=subject_snapshots,
            habit_summaries=subject_summaries,
            grade_ordinal=grade_ordinal,
            track_code=track_code,
            catalog_names=catalog_names,
            period_days=period_days,
        )
        curated_subject_signals = domain.curate_primary_bottlenecks_per_catalog(
            detected_subject_signals,
            catalog_names=catalog_names,
            active_patterns_by_catalog=active_patterns_by_catalog,
            unresolved_locks=prescription_follow_ups.unresolved_locks,
            suppressed_catalogs=suppressed_catalogs,
        )
        subject_bottleneck_sections = domain.build_report_sections(
            curated_subject_signals,
            pattern_occurrences=pattern_occurrences,
            catalog_names=catalog_names,
        )
        subject_active_prescriptions: dict[
            domain.CatalogId, domain.PrescriptionType | None
        ] = {sig.catalog_id: sig.prescription_type for sig in curated_subject_signals}

        # 5. Track 2: SECTION-level Surgical Gap Detection + Backlog Wake-Up + Top-2 Cap
        section_snapshots = domain.hydrate_section_snapshots(exam_tuples)
        detected_section_signals = domain.detect_pattern_signals(
            habits=habits,
            snapshots=section_snapshots,
            habit_summaries=question_summaries,
            grade_ordinal=grade_ordinal,
            track_code=track_code,
            catalog_names=catalog_names,
            period_days=period_days,
        )
        curated_section_signals = domain.curate_primary_bottlenecks_per_catalog(
            detected_section_signals,
            catalog_names=catalog_names,
            active_patterns_by_catalog=active_patterns_by_catalog,
            unresolved_locks=prescription_follow_ups.unresolved_locks,
            suppressed_catalogs=suppressed_catalogs,
        )
        section_selection = domain.select_upcoming_section_bottlenecks(
            curated_section_signals=curated_section_signals,
            subject_active_prescriptions=subject_active_prescriptions,
            ledger=ledger,
            upcoming_context=upcoming_context,
            suppressed_catalogs=suppressed_catalogs,
            unresolved_locks=prescription_follow_ups.unresolved_locks,
            pattern_occurrences=pattern_occurrences,
            catalog_names=catalog_names,
        )

        # 6. Combine all active report sections (Mastery + Milestones + SUBJECT + Top-2 SECTION)
        all_sections: list[domain.InsightReportSection] = (
            list(mastery_sections_map.values())
            + prescription_follow_ups.milestone_sections
            + subject_bottleneck_sections
            + section_selection.active_sections
        )

        # 7. Group into hierarchical SUBJECT Groups with Silent Filter
        subjects = domain.build_hierarchical_subject_groups(
            sections=all_sections,
            subject_scores=subject_scores,
            catalog_names=catalog_names,
            catalog_to_parent_subject=section_to_subject,
        )

        return models.PreparedReportSignals(
            report=report,
            student_name=student_name,
            exam_titles=exam_titles,
            catalog_names=catalog_names,
            detected_signals=detected_subject_signals + detected_section_signals,
            curated_signals=curated_subject_signals + curated_section_signals,
            sections=all_sections,
            subjects=subjects,
            backlogged_section_signals=section_selection.backlogged_signals,
            woken_prescription_ids=section_selection.woken_prescription_ids,
        )

    async def synthesize_report_narrative(
        self,
        command: models.SynthesizeReportNarrativeCommand,
    ) -> None:
        now = self._clock()

        prepared = await self.prepare_report_signals(command.report_id)

        # Build prompt and call narrative synthesizer (Zero DB connections held)
        user_prompt = prompt_builder.build_narrative_user_prompt(
            student_name=prepared.student_name,
            period_start=prepared.report.period_start_date,
            period_end=prepared.report.period_end_date,
            sections=tuple(prepared.sections),
            has_habit_telemetry=prepared.report.has_habit_telemetry,
            subjects=prepared.subjects,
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
        subject_overviews: dict[str, str] = {
            s.subject_id: s.overview_narrative for s in synth_result.subjects
        }
        structured_payload = domain.assemble_structured_report(
            sections=prepared.sections,
            general_narrative=synth_result.general_narrative,
            section_narratives=section_narratives,
            has_habit_telemetry=prepared.report.has_habit_telemetry,
            subjects=prepared.subjects,
            subject_overviews=subject_overviews,
        )

        # --- Phase 3: Short Atomic Write Transaction (< 5ms) ---
        async with self._session_maker.begin() as session:
            re_report = await self._repo.get_by_id(session, id=command.report_id)
            if re_report is None:
                raise errors.ReportNotFound()

            assigned_counselor_id = (
                await self._counselor_lookup.find_counselor_for_student(
                    session, student_id=re_report.student_id
                )
            )
            has_assigned_counselor = assigned_counselor_id is not None

            re_report.complete_synthesis(
                payload=structured_payload,
                has_assigned_counselor=has_assigned_counselor,
                at=now,
            )

            await self._repo.update_report(session, report=re_report)

            # Persist pattern occurrences, ACTIVE prescriptions, woken backlog items,
            # and DORMANT_BACKLOG section debts via StudentHabitLedger
            ledger = await self._repo.get_habit_ledger(
                session, student_id=re_report.student_id
            )

            for woken_id in prepared.woken_prescription_ids:
                ledger.wake_up_backlog_prescription(prescription_id=woken_id, at=now)

            for sec in structured_payload.sections:
                if sec.category is not domain.InsightCategory.BOTTLENECK:
                    continue

                if (
                    sec.evidence.metrics.diagnostic_facts.get("is_backlog_wakeup")
                    is True
                ):
                    continue

                subject_id = sec.subject_id or sec.catalog_id
                pat = ledger.register_pattern_occurrence(
                    pattern_type=sec.pattern_type,
                    catalog_id=sec.catalog_id,
                    catalog_scope=sec.catalog_scope,
                    subject_id=subject_id,
                    at=now,
                )
                if (
                    sec.recommendation.confidence_level
                    is domain.ConfidenceLevel.CONFIRMED
                ):
                    pat.status = domain.PatternStatus.CONFIRMED

                if sec.recommendation.prescription_type is not None:
                    baseline_err_count, baseline_err_rate = (
                        domain.extract_report_section_baseline_metrics(sec)
                    )
                    ledger.supersede_pending_prescriptions_for_pattern(pat.id, at=now)
                    ledger.add_prescription(
                        pattern_id=pat.id,
                        prescription_type=sec.recommendation.prescription_type,
                        target_catalog_id=sec.catalog_id,
                        target_minutes=sec.recommendation.target_minutes,
                        activation_status=domain.PrescriptionActivationStatus.ACTIVE,
                        baseline_error_count=baseline_err_count,
                        baseline_error_rate=baseline_err_rate,
                        at=now,
                        report_id=re_report.id,
                    )

            for backlogged in prepared.backlogged_section_signals:
                sig = backlogged.signal
                pat = ledger.register_pattern_occurrence(
                    pattern_type=sig.pattern_type,
                    catalog_id=sig.catalog_id,
                    catalog_scope=domain.CatalogScope.SECTION,
                    subject_id=backlogged.subject_id,
                    at=now,
                )
                if sig.prescription_type is not None:
                    ledger.supersede_pending_prescriptions_for_pattern(pat.id, at=now)
                    ledger.add_prescription(
                        pattern_id=pat.id,
                        prescription_type=sig.prescription_type,
                        target_catalog_id=sig.catalog_id,
                        target_minutes=sig.target_minutes,
                        activation_status=(
                            domain.PrescriptionActivationStatus.DORMANT_BACKLOG
                        ),
                        baseline_error_count=sig.error_frequency,
                        baseline_error_rate=sig.computed_error_rate,
                        at=now,
                        report_id=re_report.id,
                    )

            await self._repo.save_habit_ledger(session, ledger=ledger)

            events = re_report.collect_events()
            if events:
                await self._outbox_writer.write(
                    session=session, events=events, schema_version=1
                )
