"""Speed Deficit (Poor Time Management) end-to-end tests across all clinical tiers and policies."""

import asyncio
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa

from src.modules.insight import domain
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import InsightReportModel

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
def test_speed_deficit_fallback_claim_lifecycle(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 1: Fallback speed deficit detection (telemetry ratio < 25%) and worker claim lifecycle.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student took two consecutive real exams ("آزمون ماز ۵ مهر" and "آزمون قلم‌چی ۱۹ مهر").
       - In both exams, significant errors in Mathematics were classified under the wrong reason
         `POOR_TIME_MANAGEMENT` (4 in exam 1, 3 in exam 2).
       - Because this condition repeats across multiple exams, the engine classifies it with
         `PatternStability.PERSISTENT` (clean_exams=()).
    3. Study Telemetry Evidence:
       - During the biweekly window, the student logged 80 minutes of Mathematics study (60 min
         general study + 20 min review), but dedicated only 10 minutes to timed question practice
         (`timed_question_minutes = 10`).
       - The timed practice ratio is 10 / 80 = 12.5%, which is well below the clinical benchmark
         threshold of 25% (`DEFAULT_BENCHMARK_TIMED_PRACTICE_RATIO = 0.25`).
       - The student has adequate educational practice mastery (7/10 = 70% >= 50% threshold),
         confirming that speed—not fundamental conceptual inability—is the true bottleneck.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Action Text: "اضافه کردن ۱ باکس تست زمان‌دار به برنامه مطالعاتی هفتگی" (`target_block_count = 1`).
    3. Clinical Objective:
       - The root cause of the student's exam time deficit is insufficient exposure to timed pacing
         during daily preparation.
       - The remedy prescribes scheduling one additional weekly timed question block to train
         time-allocation instincts under exam-like constraints without causing student burnout.

    Lifecycle Verification:
    -----------------------
    - Preview Mode (`claim=False`): Verifies database report status remains `GENERATING` without taking locks.
    - Worker Claim Mode (`claim=True`): Verifies atomic state transition to `SYNTHESIZING` in PostgreSQL.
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
                    first_name="علی",
                    last_name="محمدی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 80 mins study (60 min study + 20 min review), only 10 mins timed practice (12.5% < 25%)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=10,
                    practice_question_minutes=0,
                    question_blocks_executed_count=2,
                )

                await repo.upsert_block_question_result(
                    session,
                    block_id=uuid4(),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=10,
                    correct_count=7,
                    wrong_count=3,
                    unanswered_count=0,
                )

                exam_id_1 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_1,
                    student_id=student_id,
                    exam_title="آزمون ماز ۵ مهر",
                    exam_date=date(2026, 10, 6),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 7,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 4},
                        }
                    ],
                )

                exam_id_2 = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id_2,
                    student_id=student_id,
                    exam_title="آزمون قلم‌چی ۱۹ مهر",
                    exam_date=date(2026, 10, 13),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 60.0,
                            "total_questions": 20,
                            "correct_count": 12,
                            "wrong_count": 6,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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
                    exam_analysis_ids=(exam_id_1, exam_id_2),
                )

            worker_service = make_worker_service(session_maker, repo, now)

            # 1. Preview mode (claim=False)
            prepared_preview = await worker_service.prepare_report_signals(
                report_id, claim=False
            )

            assert prepared_preview.report.id == report_id
            assert prepared_preview.student_name == "علی"
            assert set(prepared_preview.exam_titles) == {
                "آزمون ماز ۵ مهر",
                "آزمون قلم‌چی ۱۹ مهر",
            }
            assert math_catalog_id in prepared_preview.catalog_names
            subject_name, _ = prepared_preview.catalog_names[math_catalog_id]
            assert "ریاضی" in subject_name

            assert len(prepared_preview.detected_signals) >= 1
            speed_sig = next(
                s
                for s in prepared_preview.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert speed_sig.category is domain.InsightCategory.BOTTLENECK
            assert (
                speed_sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            )
            assert speed_sig.stability is domain.PatternStability.PERSISTENT
            assert set(speed_sig.triggered_exams) == {
                "آزمون ماز ۵ مهر",
                "آزمون قلم‌چی ۱۹ مهر",
            }
            assert speed_sig.clean_exams == ()

            assert len(prepared_preview.sections) >= 1
            speed_section = next(
                s
                for s in prepared_preview.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert speed_section.category is domain.InsightCategory.BOTTLENECK
            assert (
                speed_section.recommendation.prescription_type
                is domain.PrescriptionType.ADD_TIMED_TESTS
            )
            assert speed_section.evidence.chart is not None
            assert speed_section.catalog_id == math_catalog_id

            # Verify DB row is still GENERATING
            async with session_maker.begin() as session:
                raw_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert raw_report is not None
                assert raw_report.status is domain.InsightReportStatus.GENERATING

            # 2. Claim mode (claim=True)
            prepared_claimed = await worker_service.prepare_report_signals(
                report_id, claim=True
            )
            assert (
                prepared_claimed.report.status
                is domain.InsightReportStatus.SYNTHESIZING
            )

            async with session_maker.begin() as session:
                raw_claimed_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert raw_claimed_report is not None
                assert (
                    raw_claimed_report.status is domain.InsightReportStatus.SYNTHESIZING
                )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_foundational_mastery_gate(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 2: Foundational Mastery Gate (<50% educational accuracy overrules speed deficit).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Exam Evidence:
       - The student logged 4 error reasons of `POOR_TIME_MANAGEMENT` in their exam analysis.
    3. Habit & Mastery Evidence:
       - In educational question blocks, the student attempted 20 questions but solved only 6 correctly.
       - The educational mastery rate is 6 / 20 = 30.0%, falling severely below the 50% foundational threshold.
       - Clinical Insight: The student attributes exam errors to "running out of time", but their learning
         data reveals that fundamental conceptual gaps are the root bottleneck. Forcing timed tests on
         unmastered concepts causes cognitive overload and cements incorrect problem-solving habits.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE`.
    2. Target: 2 blocks (`target_block_count = 2`).
    3. Action Text: "تمرکز بر حل تست‌های آموزشی بدون زمان جهت تثبیت مفاهیم و الگوهای حل".
    4. Chart: Ratio comparison comparing the student's 30% educational mastery against the 70% threshold.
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
                    first_name="مهسا",
                    last_name="رضایی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 2 executed question blocks with 100 mins total
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=0,
                    practice_question_minutes=20,
                    question_blocks_executed_count=2,
                )

                # Educational block results: 20 attempted, only 6 correct (30% < 50% gate)
                await repo.upsert_block_question_result(
                    session,
                    block_id=uuid4(),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.EDUCATIONAL,
                    attempted_count=20,
                    correct_count=6,
                    wrong_count=14,
                    unanswered_count=0,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون سنجش ریاضی",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 35.0,
                            "total_questions": 20,
                            "correct_count": 7,
                            "wrong_count": 11,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 4},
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

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                sig.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert sig.target_block_count == 2
            assert sig.chart.student_value == 30.0
            assert sig.chart.recommended_value == 70.0
            assert sig.chart.unit == "PERCENT"
            assert "مفهومی" in sig.headline

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.recommendation.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert section.recommendation.target_block_count == 2
            assert "تست‌های آموزشی بدون زمان" in section.recommendation.action_text
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_tier1_minor_pace_deficit(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 3: Tier 1 Minor Pace Deficit (1.0x < pace_ratio <= 1.30x).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Pace Benchmark Context:
       - Grade 12 Experimental track Mathematics has a standard pace of 90 seconds per question.
    3. Measured Pace Evidence:
       - The student logged 20 timed questions in 2160 seconds (36 minutes).
       - Actual Pace = 2160 / 20 = 108.0 seconds per question.
       - Pace Ratio = 108.0 / 90.0 = 1.20x.
       - Because 1.0x < 1.20x <= 1.30x, this is classified as Tier 1 (Minor Deficit).
       - The student possesses solid understanding but loses ~18 seconds per question due to lack
         of strict pacing rhythm.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 1 block (`target_block_count = 1`).
    3. Action Text: Includes practicing the standard 90s rhythm and "زمان نقصانی" (time deduction technique).
    4. Headline: "تنظیم ریتم و سرعت تست‌زنی با زمان نقصانی".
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
                    first_name="سینا",
                    last_name="صالحی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 36 mins timed questions (2160 seconds)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=36,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # 20 questions in timed block (2160s / 20 = 108s -> ratio 1.20x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=uuid4(),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=15,
                    wrong_count=5,
                    unanswered_count=0,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون مرحله‌ای قلم‌چی",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 65.0,
                            "total_questions": 20,
                            "correct_count": 13,
                            "wrong_count": 5,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.target_block_count == 1
            assert sig.diagnostic_facts.get("pace_ratio") == 1.20
            assert "زمان نقصانی" in sig.action_text
            assert "زمان نقصانی" in sig.headline

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.recommendation.prescription_type
                is domain.PrescriptionType.ADD_TIMED_TESTS
            )
            assert section.recommendation.target_block_count == 1
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_tier2_moderate_pace_deficit(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 4: Tier 2 Moderate Pace Deficit (1.30x < pace_ratio <= 1.70x).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Pace Benchmark Context:
       - Grade 12 Experimental track Mathematics has a standard pace of 90 seconds per question.
    3. Measured Pace Evidence:
       - The student logged 20 timed questions in 2700 seconds (45 minutes).
       - Actual Pace = 2700 / 20 = 135.0 seconds per question.
       - Pace Ratio = 135.0 / 90.0 = 1.50x.
       - Because 1.30x < 1.50x <= 1.70x, this is classified as Tier 2 (Moderate Deficit).
       - Immediately forcing the student down to 90s would cause frustration and high error rates.
         Therefore, a stepped target of 125% of standard pace is calculated (90 * 1.25 = 112s).

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 2 blocks (`target_block_count = 2`).
    3. Action Text: Prescribes stepwise pace reduction toward 112 seconds and triage strategy ("ضربدر و منها").
    4. Headline: "بهبود پله‌ای سرعت تست‌زنی و مدیریت زمان".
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
                    first_name="پوریا",
                    last_name="عباسی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 45 mins timed questions (2700 seconds)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    study_minutes=70,
                    review_minutes=20,
                    timed_question_minutes=45,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # 20 questions in timed block (2700s / 20 = 135s -> ratio 1.50x)
                await repo.upsert_block_question_result(
                    session,
                    block_id=uuid4(),
                    student_id=student_id,
                    date=date(2026, 10, 6),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=14,
                    wrong_count=6,
                    unanswered_count=0,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون جامع ماز",
                    exam_date=date(2026, 10, 9),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 6,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 4},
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

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS
            assert sig.target_block_count == 2
            assert sig.diagnostic_facts.get("pace_ratio") == 1.50
            assert "112" in sig.action_text  # stepped target: 90 * 1.25 = 112
            assert "ضربدر و منها" in sig.action_text

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert section.recommendation.target_block_count == 2
            assert "پله‌ای" in section.headline
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_tier3_severe_pace_deficit(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 5: Tier 3 Severe Pace Deficit (pace_ratio > 1.70x).

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Pace Benchmark Context:
       - Grade 12 Experimental track Mathematics has a standard pace of 90 seconds per question.
    3. Measured Pace Evidence:
       - The student logged 20 timed questions in 3600 seconds (60 minutes).
       - Actual Pace = 3600 / 20 = 180.0 seconds per question.
       - Pace Ratio = 180.0 / 90.0 = 2.0x.
       - Because 2.0x > 1.70x, this is classified as Tier 3 (Severe Pace Deficit).
       - Taking twice the allocated exam time indicates that the student has not internalized
         question typology or calculation shortcuts. Forcing timed testing here leads to panic.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE`.
    2. Target: 2 blocks (`target_block_count = 2`).
    3. Action Text: "حل مجموعه‌های تستی با زمان آزاد برای یادگیری تیپ‌بندی و افزایش سرعت محاسبات".
    4. Headline: "چالش جدی در سرعت حل و نیاز به تسلط بر الگوهای تست".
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
                    first_name="آرمان",
                    last_name="قاسمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 60 mins timed questions (3600 seconds)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 7),
                    catalog_id=math_catalog_id,
                    study_minutes=60,
                    review_minutes=20,
                    timed_question_minutes=60,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # 20 questions in 3600s -> 180s/q -> ratio 2.0x (> 1.70x Tier 3)
                await repo.upsert_block_question_result(
                    session,
                    block_id=uuid4(),
                    student_id=student_id,
                    date=date(2026, 10, 7),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=20,
                    correct_count=13,
                    wrong_count=7,
                    unanswered_count=0,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون آزمایشی سنجش",
                    exam_date=date(2026, 10, 10),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 8,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 5},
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

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                sig.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert sig.target_block_count == 2
            assert sig.diagnostic_facts.get("pace_ratio") == 2.0
            assert "زمان آزاد" in sig.action_text
            assert "تیپ‌بندی" in sig.action_text

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.recommendation.prescription_type
                is domain.PrescriptionType.STRENGTHEN_FOUNDATIONAL_PRACTICE
            )
            assert section.recommendation.target_block_count == 2
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_speed_deficit_unreported_blocks_encouragement_policy(
    insight_containers: ContainerEndpoints,
) -> None:
    """Scenario 6: Encouragement Policy triggered by executed blocks without submitted reports.

    Clinical Pattern Detection Rationale:
    ------------------------------------
    1. Pattern Detected: `PatternType.SPEED_DEFICIT` (Category: `InsightCategory.BOTTLENECK`).
    2. Telemetry Compliance Gap:
       - In daily study telemetry, the student completed 3 question blocks in the study room
         (`question_blocks_executed_count = 3`).
       - However, the student submitted only 1 question result report (`reported_blocks_count = 1`).
       - Unreported blocks count = 3 - 1 = 2 unreported blocks.
    3. Clinical Objective:
       - Because 2 blocks were unrecorded, exact seconds-per-question cannot be computed with full
         precision (`pace_ratio` is None in fallback mode).
       - Kaika's encouragement policy flags `unreported_blocks_count = 2` in the diagnostic facts
         and section evidence metrics to constructively urge the student to log question outcomes.

    Prescription Recommendation Rationale:
    --------------------------------------
    1. Prescribed Remedy: `PrescriptionType.ADD_TIMED_TESTS`.
    2. Target: 1 block (`target_block_count = 1`).
    3. Verification: Asserts `unreported_blocks_count == 2` in diagnostic facts across signal and section.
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
                    first_name="رویا",
                    last_name="کریمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                # 3 executed question blocks logged in timer telemetry
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    study_minutes=90,
                    review_minutes=20,
                    timed_question_minutes=15,
                    practice_question_minutes=0,
                    question_blocks_executed_count=3,
                )

                # Only 1 question result report submitted (3 executed - 1 reported = 2 unreported)
                await repo.upsert_block_question_result(
                    session,
                    block_id=uuid4(),
                    student_id=student_id,
                    date=date(2026, 10, 5),
                    catalog_id=math_catalog_id,
                    question_mode=domain.TelemetryQuestionMode.TIMED,
                    attempted_count=5,
                    correct_count=4,
                    wrong_count=1,
                    unanswered_count=0,
                )

                exam_id = domain.ExamAnalysisId(uuid4())
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=student_id,
                    exam_title="آزمون آزمایشی قلم‌چی",
                    exam_date=date(2026, 10, 8),
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 50.0,
                            "total_questions": 20,
                            "correct_count": 10,
                            "wrong_count": 8,
                            "unanswered_count": 2,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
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

            sig = next(
                s
                for s in prepared.detected_signals
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert sig.diagnostic_facts.get("unreported_blocks_count") == 2
            assert sig.diagnostic_facts.get("pace_ratio") is None
            assert sig.prescription_type is domain.PrescriptionType.ADD_TIMED_TESTS

            section = next(
                s
                for s in prepared.sections
                if s.pattern_type is domain.PatternType.SPEED_DEFICIT
            )
            assert (
                section.evidence.metrics.diagnostic_facts.get("unreported_blocks_count")
                == 2
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())
