"""Insight end-to-end tests for broad lifecycle workflows with real PostgreSQL and real data."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa

from src.modules.insight import application, domain
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import StudentPatternModel

from .support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    make_worker_service,
    seed_student_account_and_profile,
)


@pytest.mark.e2e
def test_insight_prepare_report_signals_superpower_winning_formula_and_history(
    insight_containers: ContainerEndpoints,
) -> None:
    """Perspective 2: Superpower Winning Formula detection and tracker history reconciliation.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.WINNING_FORMULA` (Category: `InsightCategory.SUPERPOWER`).
    2. Exam Evidence:
       - In "آزمون فیزیک سنجش", the student scored 90% in Physics with 18 correct answers, 0 wrong
         answers, and 2 unanswered questions out of 20.
       - Zero-Error Mastery Rule: The subject has 0 errors and >= 5 questions (`wrong_count == 0`,
         `total_questions == 20`), satisfying the zero-error mastery heuristic.
       - High Accuracy: The accuracy rate is 18 / 20 = 90.0%, easily exceeding the 70% threshold.
    3. Study Telemetry Evidence:
       - The student maintained exemplary study telemetry in Physics: 120 minutes of study,
         40 minutes of review, 30 minutes of timed practice, and 50 minutes of general practice.
       - This confirms that top exam marks are supported by disciplined preparation rather than
         random guesswork.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `prescription_type = None`.
    2. Action Text: "تثبیت و استمرار الگوی مطالعاتی فعلی در این درس" (`target_block_count = 0`).
    3. Clinical Objective:
       - Superpowers celebrate and reinforce existing student strengths. They do not impose
         corrective work or burdensome task blocks.
       - Instead, the guidance encourages the student to sustain their current high-yield routines
         in Physics and consider translating these strategies to weaker subjects.
    4. Historical Tracking Progression:
       - PostgreSQL contains an existing `StudentPatternModel` with `occurrences_count = 2`.
       - Because prior occurrences >= 1, confidence is promoted to `ConfidenceLevel.CONFIRMED`
         and `repetition_count` advances to 3 (2 previous + 1 current).
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, _, physics_catalog_id = (
                get_official_curriculum_and_subjects()
            )

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="سارا",
                    last_name="احمدی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            tracker_id = domain.PatternTrackerId(uuid4())

            async with session_maker.begin() as session:
                # Seed pre-existing pattern tracker with 2 previous occurrences
                tracker_values: dict[Any, Any] = {
                    StudentPatternModel.id: tracker_id,
                    StudentPatternModel.student_id: student_id,
                    StudentPatternModel.pattern_type: domain.PatternType.WINNING_FORMULA,
                    StudentPatternModel.catalog_id: physics_catalog_id,
                    StudentPatternModel.status: domain.PatternStatus.CONFIRMED,
                    StudentPatternModel.occurrences_count: 2,
                    StudentPatternModel.first_detected_at: now,
                    StudentPatternModel.last_detected_at: now,
                }
                await session.execute(
                    sa.insert(StudentPatternModel).values(tracker_values)
                )

                # Balanced positive study habits
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 8),
                    catalog_id=physics_catalog_id,
                    study_minutes=120,
                    review_minutes=40,
                    timed_question_minutes=30,
                    practice_question_minutes=50,
                    question_blocks_executed_count=3,
                )

                # High-performing exam on Physics: 18 correct, 0 wrong, 2 unanswered (90% accuracy)
                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون فیزیک سنجش",
                    exam_date=date(2026, 10, 10),
                    subjects=[
                        {
                            "subject_id": str(physics_catalog_id),
                            "score_percentage": 90.0,
                            "total_questions": 20,
                            "correct_count": 18,
                            "wrong_count": 0,
                            "unanswered_count": 2,
                            "reasons_count": {},
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await repo.add_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id, claim=False
            )

            assert prepared.student_name == "سارا"
            assert prepared.exam_titles == ("آزمون فیزیک سنجش",)

            # Superpower detection
            superpower_sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.WINNING_FORMULA
            )
            assert superpower_sig.category is domain.InsightCategory.SUPERPOWER
            assert superpower_sig.catalog_id == physics_catalog_id
            assert superpower_sig.prescription_type is None

            # Existing pattern occurrences and tracker mapping
            pattern_key = (domain.PatternType.WINNING_FORMULA, physics_catalog_id)
            assert prepared.existing_pattern_occurrences.get(pattern_key) == 2
            assert prepared.existing_pattern_ids.get(pattern_key) == tracker_id

            # Recommendation confidence promoted to CONFIRMED due to pre-existing tracker
            win_section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.WINNING_FORMULA
            )
            assert (
                win_section.recommendation.confidence_level
                is domain.ConfidenceLevel.CONFIRMED
            )
            assert (
                win_section.recommendation.repetition_count == 3
            )  # 2 previous + 1 current
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_insight_prepare_report_signals_curation_priority_and_multi_patterns(
    insight_containers: ContainerEndpoints,
) -> None:
    """Perspective 3: Multi-signal curation ordering Superpowers and Bottlenecks by impact.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Patterns Detected:
       - `PatternType.EBBINGHAUS_DECAY` on Mathematics (Category: `InsightCategory.BOTTLENECK`).
       - `PatternType.WINNING_FORMULA` on Physics (Category: `InsightCategory.SUPERPOWER`).
    2. Evidence for Ebbinghaus Decay (Mathematics):
       - Exam: In "آزمون جامع مرحله ۱", the student scored 45% on Math and recorded 5 errors with
         reason `"FORGOTTEN"`.
       - Telemetry: The student logged only 15 minutes of review time for Mathematics during the cycle,
         failing the 45-minute clinical threshold needed to counteract memory decay.
    3. Evidence for Winning Formula (Physics):
       - Exam: In the same exam, the student scored 95% on Physics (19 correct, 0 wrong out of 20),
         fulfilling zero-error mastery and breakthrough accuracy (> 70%).

    Prescription Recommendation Rationale:
    --------------------------------------
    1. For Ebbinghaus Decay:
       - Prescribed Remedy: `PrescriptionType.INCREASE_REVIEW_DOSAGE`.
       - Action Text: "اختصاص یک بازه مرور ۴۸ تا ۷۲ ساعت قبل از آزمون" (`target_block_count = 1`).
       - Clinical Objective: Direct targeted spaced repetition prior to exams to solidify long-term
         memory retention and eliminate preventable forgetfulness errors.
    2. For Winning Formula:
       - Prescribed Remedy: `None` (positive reinforcement to maintain momentum).
    3. Curation & Prioritization:
       - Demonstrates the curation policy: signals are sorted by `mark_impact`, balancing top
         superpowers and bottlenecks so the student receives balanced guidance rather than pure criticism.
       - Generates sequentially numbered section identifiers (`section_1_...`, `section_2_...`).
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, physics_catalog_id = (
                get_official_curriculum_and_subjects()
            )

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="مهدی",
                    last_name="کاظمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Insufficient review for Math (15 mins < 45 min threshold) -> Ebbinghaus decay
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    study_minutes=70,
                    review_minutes=15,
                    timed_question_minutes=25,
                    practice_question_minutes=15,
                    question_blocks_executed_count=2,
                )

                # High practice for Physics -> Winning formula
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 7),
                    catalog_id=physics_catalog_id,
                    study_minutes=100,
                    review_minutes=45,
                    timed_question_minutes=30,
                    practice_question_minutes=40,
                    question_blocks_executed_count=3,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون جامع مرحله ۱",
                    exam_date=date(2026, 10, 9),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 45.0,
                            "total_questions": 20,
                            "correct_count": 9,
                            "wrong_count": 8,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 5},
                        },
                        {
                            "subject_id": str(physics_catalog_id),
                            "score_percentage": 95.0,
                            "total_questions": 20,
                            "correct_count": 19,
                            "wrong_count": 0,
                            "unanswered_count": 1,
                            "reasons_count": {},
                        },
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await repo.add_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id, claim=False
            )

            pattern_types = {s.pattern_type for s in prepared.detected_signals}
            assert domain.PatternType.EBBINGHAUS_DECAY in pattern_types
            assert domain.PatternType.WINNING_FORMULA in pattern_types

            # Curated signals contains both Superpower and Bottleneck
            categories = {s.category for s in prepared.curated_signals}
            assert domain.InsightCategory.SUPERPOWER in categories
            assert domain.InsightCategory.BOTTLENECK in categories

            # Sections are built and ordered sequentially
            assert len(prepared.sections) == 2
            assert prepared.sections[0].section_id == "section_1_winning_formula"
            assert prepared.sections[1].section_id == "section_2_ebbinghaus_decay"

            ebbinghaus_sec = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.EBBINGHAUS_DECAY
            )
            assert (
                ebbinghaus_sec.recommendation.prescription_type
                is domain.PrescriptionType.INCREASE_REVIEW_DOSAGE
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_insight_prepare_report_signals_clean_profile_no_anomalies(
    insight_containers: ContainerEndpoints,
) -> None:
    """Perspective 4: Clean student profile with balanced performance yielding no pattern anomalies.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Patterns Detected: None (`detected_signals = []`, `curated_signals = []`, `sections = []`).
    2. Exam Evidence:
       - In "آزمون استاندارد", the student scored a standard 60% in Mathematics (12 correct, 8 wrong).
       - Critically, the student recorded NO specific error reasons (`reasons_count = {}`), meaning
         neither `POOR_TIME_MANAGEMENT` nor `FORGOTTEN` was flagged as a systemic issue.
    3. Study Telemetry Evidence:
       - The student logged 60 minutes of study, 50 minutes of review, 30 minutes of timed practice,
         and 20 minutes of practice.
       - Review time (50 min) satisfies the 45-min Ebbinghaus threshold.
       - Timed test ratio (30 / 110 = 27.2%) satisfies the 25% pace benchmark threshold.
       - Performance does not meet superpower thresholds (< 70% accuracy and > 0 errors).

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: None.
    2. Clinical Objective:
       - To preserve credibility and prevent alarm fatigue, the insight engine must not manufacture
         artificial diagnoses when a student's study habits and exam errors represent normal variance.
       - Verifies that report preparation completes cleanly without generating phantom sections.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="رضا",
                    last_name="صادقی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # Normal balanced telemetry
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=50,
                    timed_question_minutes=30,
                    practice_question_minutes=20,
                    question_blocks_executed_count=2,
                )

                # Normal exam: 60% accuracy, no special wrong reasons
                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون استاندارد",
                    exam_date=date(2026, 10, 7),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 8,
                            "unanswered_count": 0,
                            "reasons_count": {},
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await repo.add_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id, claim=False
            )

            assert prepared.student_name == "رضا"
            assert prepared.exam_titles == ("آزمون استاندارد",)
            assert len(prepared.detected_signals) == 0
            assert len(prepared.curated_signals) == 0
            assert len(prepared.sections) == 0
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_insight_prepare_report_signals_missing_telemetry_graceful_handling(
    insight_containers: ContainerEndpoints,
) -> None:
    """Perspective 5: Graceful execution when habit telemetry is disabled or missing.

    Clinical Pattern Detection & Context Rationale:
    ----------------------------------------------
    1. Context:
       - Supports students who utilize Kaika exclusively for exam analysis without participating in
         study rooms or logging daily study blocks (`has_habit_telemetry = False`).
    2. Robustness & Invariant Rationale:
       - The engine must degrade gracefully when telemetry tables in PostgreSQL contain no rows for
         the student.
       - Verifies that aggregation queries, division operations (preventing ZeroDivisionError), and
         summary payloads run safely.
       - Telemetry-dependent patterns (e.g., speed deficit habit checks, Ebbinghaus review dosage)
         gracefully handle null snapshots without throwing unhandled exceptions.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="نرگس",
                    last_name="کریمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # No daily telemetry or question blocks seeded!
                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون مستقل",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 6,
                            "unanswered_count": 4,
                            "reasons_count": {},
                        }
                    ],
                )

                report_id = domain.InsightReportId(uuid4())
                await repo.add_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(exam_id,),
                )

            worker_service = make_worker_service(session_maker, repo, now)
            prepared = await worker_service.prepare_report_signals(
                report_id, claim=False
            )

            assert prepared.report.has_habit_telemetry is False
            assert prepared.student_name == "نرگس"
            assert prepared.exam_titles == ("آزمون مستقل",)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_insight_prepare_report_signals_error_conditions(
    insight_containers: ContainerEndpoints,
) -> None:
    """Perspective 6: Boundary error conditions: non-existent reports and state transition invariants.

    Domain & Application Invariant Rationale:
    ----------------------------------------
    1. Report Lookup Guard:
       - Requesting preparation for a non-existent `InsightReportId` raises `application.ReportNotFound`.
    2. Immutability Protection:
       - Finalized reports in terminal statuses (`PUBLISHED`, `EXPIRED_AUTO_PUBLISHED`, `REJECTED`)
         are permanently immutable.
       - Attempting to claim (`claim=True`) a `PUBLISHED` report raises `domain.ReportImmutableError`.
    3. State Transition Guard:
       - Reports must be in `GENERATING` status to transition to `SYNTHESIZING`.
       - Attempting to claim a report already in `PENDING_COUNSELOR_REVIEW` raises
         `domain.InvalidReportStatusTransitionError`.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            student_id = domain.UserId(uuid4())
            now = datetime.now(UTC)
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 14)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="امیر",
                    last_name="حسینی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            worker_service = make_worker_service(session_maker, repo, now)

            # 1. Non-existent report -> ReportNotFound
            with pytest.raises(application.ReportNotFound):
                await worker_service.prepare_report_signals(
                    domain.InsightReportId(uuid4())
                )

            # 2. Terminal report claimed -> ReportImmutableError
            published_report_id = domain.InsightReportId(uuid4())
            exam_id = domain.ExamAnalysisId(uuid4())

            async with session_maker.begin() as session:
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون نهایی",
                    exam_date=date(2026, 10, 10),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 70.0,
                            "total_questions": 10,
                            "correct_count": 7,
                            "wrong_count": 3,
                            "unanswered_count": 0,
                            "reasons_count": {},
                        }
                    ],
                )
                await repo.add_report(
                    session,
                    id=published_report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.PUBLISHED,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            with pytest.raises(domain.ReportImmutableError):
                await worker_service.prepare_report_signals(
                    published_report_id, claim=True
                )

            # 3. Non-terminal invalid state claimed -> InvalidReportStatusTransitionError
            pending_report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await repo.add_report(
                    session,
                    id=pending_report_id,
                    student_id=student_id,
                    period_start_date=date(2026, 10, 15),
                    period_end_date=date(2026, 10, 28),
                    status=domain.InsightReportStatus.PENDING_COUNSELOR_REVIEW,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_id,),
                )

            with pytest.raises(domain.InvalidReportStatusTransitionError):
                await worker_service.prepare_report_signals(
                    pending_report_id, claim=True
                )
        finally:
            await engine.dispose()

    asyncio.run(scenario())
