import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

import pytest
import sqlalchemy as sa

from src.modules.insight import application, domain
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import InsightReportModel
from tests.insight.e2e.support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    seed_insight_report,
    seed_student_account_and_profile,
)

from .conftest import EvalReportRecorder
from .support import (
    CATALOG_BIO_DIGESTION,
    CATALOG_CHEM_KINETICS,
    CATALOG_MATH_TRIG,
    CATALOG_PHYS_DYNAMICS,
    AuditingNarrativeSynthesizer,
    create_live_synthesizer,
    make_eval_worker_service,
    seed_eval_catalog_items,
)


@pytest.mark.eval
def test_eval_multi_exam_conflict(
    insight_containers: ContainerEndpoints,
    eval_report_recorder: EvalReportRecorder,
) -> None:
    """Scenario 1: Multi-Exam Conflict Bottlenecks (Persistent Speed Deficit + Fluctuating Ebbinghaus)."""
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            async with session_maker.begin() as session:
                await seed_eval_catalog_items(session)

            curriculum_id, _, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            start_date = date(2026, 10, 1)
            end_date = date(2026, 10, 28)

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="علی",
                    last_name="رستمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=now,
                )

            repo = PostgresInsightRepository()
            exam_1 = domain.ExamAnalysisId(uuid4())
            exam_2 = domain.ExamAnalysisId(uuid4())
            exam_3 = domain.ExamAnalysisId(uuid4())
            exam_4 = domain.ExamAnalysisId(uuid4())
            report_id = domain.InsightReportId(uuid4())

            async with session_maker.begin() as session:
                # 1. Habit telemetries: Chemistry with low timed ratio; Biology with early review
                for day in range(2, 27, 4):
                    await repo.upsert_daily_telemetry(
                        session,
                        id=domain.DailyTelemetryId(uuid4()),
                        student_id=student_id,
                        date=date(2026, 10, day),
                        catalog_id=CATALOG_CHEM_KINETICS,
                        study_minutes=60,
                        review_minutes=15,
                        timed_question_minutes=8,
                        practice_question_minutes=0,
                        question_blocks_executed_count=1,
                    )
                    await repo.upsert_daily_telemetry(
                        session,
                        id=domain.DailyTelemetryId(uuid4()),
                        student_id=student_id,
                        date=date(2026, 10, day),
                        catalog_id=CATALOG_BIO_DIGESTION,
                        study_minutes=70,
                        review_minutes=20,
                        timed_question_minutes=0,
                        practice_question_minutes=0,
                        question_blocks_executed_count=1,
                    )

                # Pre-exam review for Biology before clean exams (Oct 11 and Oct 25)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 11),
                    catalog_id=CATALOG_BIO_DIGESTION,
                    study_minutes=30,
                    review_minutes=50,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2026, 10, 25),
                    catalog_id=CATALOG_BIO_DIGESTION,
                    study_minutes=30,
                    review_minutes=55,
                    timed_question_minutes=0,
                    practice_question_minutes=0,
                    question_blocks_executed_count=1,
                )

                # 2. Exams:
                season_id = domain.ExamSeasonId(uuid4())
                # Exam 1: ماز ۵ مهر (Triggered in both Chemistry and Biology)
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_1,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=season_id,
                    exam_title="ماز ۵ مهر",
                    exam_date=date(2026, 10, 5),
                    subjects=[
                        {
                            "subject_id": str(CATALOG_CHEM_KINETICS),
                            "score_percentage": 12.0,
                            "total_questions": 20,
                            "correct_count": 2,
                            "wrong_count": 14,
                            "unanswered_count": 4,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 10},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                        {
                            "subject_id": str(CATALOG_BIO_DIGESTION),
                            "score_percentage": 45.0,
                            "total_questions": 25,
                            "correct_count": 11,
                            "wrong_count": 10,
                            "unanswered_count": 4,
                            "reasons_count": {"FORGOTTEN": 6},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                    ],
                )

                # Exam 2: قلم‌چی ۱۲ مهر (Clean in Biology)
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_2,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=season_id,
                    exam_title="قلم‌چی ۱۲ مهر",
                    exam_date=date(2026, 10, 12),
                    subjects=[
                        {
                            "subject_id": str(CATALOG_BIO_DIGESTION),
                            "score_percentage": 85.0,
                            "total_questions": 25,
                            "correct_count": 21,
                            "wrong_count": 3,
                            "unanswered_count": 1,
                            "reasons_count": {},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                # Exam 3: سنجش ۱۹ مهر (Triggered in Biology)
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_3,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=season_id,
                    exam_title="سنجش ۱۹ مهر",
                    exam_date=date(2026, 10, 19),
                    subjects=[
                        {
                            "subject_id": str(CATALOG_BIO_DIGESTION),
                            "score_percentage": 40.0,
                            "total_questions": 25,
                            "correct_count": 10,
                            "wrong_count": 12,
                            "unanswered_count": 3,
                            "reasons_count": {"FORGOTTEN": 7},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                # Exam 4: گزینه‌دو ۲۶ مهر (Clean in Biology, Triggered in Chemistry)
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_4,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=season_id,
                    exam_title="گزینه‌دو ۲۶ مهر",
                    exam_date=date(2026, 10, 26),
                    subjects=[
                        {
                            "subject_id": str(CATALOG_BIO_DIGESTION),
                            "score_percentage": 88.0,
                            "total_questions": 25,
                            "correct_count": 22,
                            "wrong_count": 2,
                            "unanswered_count": 1,
                            "reasons_count": {},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                        {
                            "subject_id": str(CATALOG_CHEM_KINETICS),
                            "score_percentage": 15.0,
                            "total_questions": 20,
                            "correct_count": 3,
                            "wrong_count": 13,
                            "unanswered_count": 4,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 9},
                            "tested_section_ids": [],
                            "sections": [],
                        },
                    ],
                )

                # 3. Add Insight Report
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_1, exam_2, exam_3, exam_4),
                )

            # Build live auditing synthesizer and worker service
            real_synthesizer = create_live_synthesizer()
            auditor = AuditingNarrativeSynthesizer(real_synthesizer)
            worker_service = make_eval_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now,
                synthesizer=auditor,
            )

            # Execute full production narrative synthesis pipeline (Lines 481-540)
            await worker_service.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=report_id)
            )

            # Query resulting payload and section records from database
            async with session_maker.begin() as session:
                report_model = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert report_model is not None
                content = report_model.report_content

            general_narrative = content.get("general_narrative", "")
            sections_data = content.get("sections", [])

            section_summaries: list[dict[str, Any]] = []
            for sec in sections_data:
                ev = sec.get("evidence", {})
                met = ev.get("metrics", {})
                rec = sec.get("recommendation", {})
                section_summaries.append(
                    {
                        "subject_topic": sec.get("headline", "نامشخص"),
                        "pattern_type": sec.get("pattern_type", "نامشخص"),
                        "mark_impact": met.get("mark_impact", 0.0),
                        "stability": met.get("stability", "نامشخص"),
                        "triggered_exams": ", ".join(
                            met.get("triggered_exams", [])
                        )
                        or "ندارد",
                        "clean_exams": ", ".join(met.get("clean_exams", []))
                        or "ندارد",
                        "narrative": sec.get("narrative", ""),
                        "action_text": rec.get("action_text", ""),
                    }
                )

            eval_report_recorder.record_scenario(
                scenario_id="multi_exam_conflict_bottlenecks",
                title="تعارض دوگانه در آزمون‌های چندگانه (شیمی و زیست‌شناسی)",
                description="دو چالش شدید و متفاوت: کمبود مداوم تست زمان‌دار در شیمی و افت نوسانی ابینگهاوس در زیست با ۴ آزمون",
                student_name="علی",
                period_start=str(start_date),
                period_end=str(end_date),
                exam_titles=(
                    "ماز ۵ مهر",
                    "قلم‌چی ۱۲ مهر",
                    "سنجش ۱۹ مهر",
                    "گزینه‌دو ۲۶ مهر",
                ),
                has_habit_telemetry=True,
                elapsed_seconds=auditor.last_elapsed_seconds,
                user_prompt=auditor.last_user_prompt,
                raw_response_json=auditor.last_result.model_dump_json(indent=2)
                if auditor.last_result
                else "{}",
                general_narrative=general_narrative,
                section_results=section_summaries,
                audit_focus_notes=(
                    "تحلیل باید تمایز واضحی بین چالش مستمر شیمی و چالش نوسانی زیست‌شناسی قائل شود.",
                    "استناد به آزمون‌های تمیز (قلم‌چی ۱۲ مهر و گزینه‌دو ۲۶ مهر) برای الگوگیری در زیست‌شناسی.",
                    "راه‌حل‌ها باید متعادل و در حد توان اجرایی دو هفته دانش‌آموز باشند.",
                ),
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.eval
def test_eval_cold_start(
    insight_containers: ContainerEndpoints,
    eval_report_recorder: EvalReportRecorder,
) -> None:
    """Scenario 2: Cold-Start Zero Telemetry Activation Bridge (Math Trigonometry)."""
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            async with session_maker.begin() as session:
                await seed_eval_catalog_items(session)

            curriculum_id, _, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            start_date = date(2026, 9, 20)
            end_date = date(2026, 10, 4)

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
            exam_1 = domain.ExamAnalysisId(uuid4())
            report_id = domain.InsightReportId(uuid4())

            async with session_maker.begin() as session:
                # Single exam with speed deficit in Trigonometry
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_1,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="سنجش ۲ مهر",
                    exam_date=date(2026, 9, 24),
                    subjects=[
                        {
                            "subject_id": str(CATALOG_MATH_TRIG),
                            "score_percentage": 30.0,
                            "total_questions": 20,
                            "correct_count": 6,
                            "wrong_count": 11,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 8},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                # Add cold-start report with NO habit telemetries
                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(exam_1,),
                )

            real_synthesizer = create_live_synthesizer()
            auditor = AuditingNarrativeSynthesizer(real_synthesizer)
            worker_service = make_eval_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now,
                synthesizer=auditor,
            )

            await worker_service.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=report_id)
            )

            async with session_maker.begin() as session:
                report_model = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert report_model is not None
                content = report_model.report_content

            general_narrative = content.get("general_narrative", "")
            sections_data = content.get("sections", [])

            section_summaries: list[dict[str, Any]] = []
            for sec in sections_data:
                ev = sec.get("evidence", {})
                met = ev.get("metrics", {})
                rec = sec.get("recommendation", {})
                section_summaries.append(
                    {
                        "subject_topic": sec.get("headline", "نامشخص"),
                        "pattern_type": sec.get("pattern_type", "نامشخص"),
                        "mark_impact": met.get("mark_impact", 0.0),
                        "stability": met.get("stability", "نامشخص"),
                        "triggered_exams": ", ".join(
                            met.get("triggered_exams", [])
                        )
                        or "ندارد",
                        "clean_exams": ", ".join(met.get("clean_exams", []))
                        or "ندارد",
                        "narrative": sec.get("narrative", ""),
                        "action_text": rec.get("action_text", ""),
                    }
                )

            eval_report_recorder.record_scenario(
                scenario_id="cold_start_zero_telemetry",
                title="شروع سرد و صفر بودن تله‌متری با افت شدید کارنامه (ریاضیات تجربی)",
                description="دانش‌آموز هیچ ساعت مطالعه‌ای با کرنومتر کایکا ثبت نکرده ولی در آزمون سنجش افت شدید ۲۰ درصدی داشته است",
                student_name="سارا",
                period_start=str(start_date),
                period_end=str(end_date),
                exam_titles=("سنجش ۲ مهر",),
                has_habit_telemetry=False,
                elapsed_seconds=auditor.last_elapsed_seconds,
                user_prompt=auditor.last_user_prompt,
                raw_response_json=auditor.last_result.model_dump_json(indent=2)
                if auditor.last_result
                else "{}",
                general_narrative=general_narrative,
                section_results=section_summaries,
                audit_focus_notes=(
                    "لحن مشاور باید کاملاً همدلانه و بدون سرزنش برای عدم ثبت ساعات مطالعه باشد.",
                    "گزارش کلی باید پل فعال‌سازی ایجاد کند: تشویق به استفاده از کرنومتر کایکا برای شفافیت مسیر.",
                    "راه‌حل تجویزی باید ساده و گام‌به‌گام باشد تا دانش‌آموز در شروع کار دچار اضطراب نشود.",
                ),
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.eval
def test_eval_extreme_boundary(
    insight_containers: ContainerEndpoints,
    eval_report_recorder: EvalReportRecorder,
) -> None:
    """Scenario 3: Extreme Boundary Anomalies (Physics Dynamics with 30h study and 0% timed tests)."""
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            await ensure_directory_seeded(session_maker)
            async with session_maker.begin() as session:
                await seed_eval_catalog_items(session)

            curriculum_id, _, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            student_id = domain.UserId(uuid4())
            start_date = date(2026, 10, 10)
            end_date = date(2026, 10, 24)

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
            exam_1 = domain.ExamAnalysisId(uuid4())
            report_id = domain.InsightReportId(uuid4())

            async with session_maker.begin() as session:
                # 30 hours (1800 minutes) total study logged, zero timed question minutes
                for day in range(11, 25):
                    await repo.upsert_daily_telemetry(
                        session,
                        id=domain.DailyTelemetryId(uuid4()),
                        student_id=student_id,
                        date=date(2026, 10, day),
                        catalog_id=CATALOG_PHYS_DYNAMICS,
                        study_minutes=128,
                        review_minutes=0,
                        timed_question_minutes=0,
                        practice_question_minutes=0,
                        question_blocks_executed_count=1,
                    )

                # Single exam with 100% time-management errors in Physics
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_1,
                    student_id=student_id,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.GHALAMCHI,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="قلم‌چی ۲ آبان",
                    exam_date=date(2026, 10, 23),
                    subjects=[
                        {
                            "subject_id": str(CATALOG_PHYS_DYNAMICS),
                            "score_percentage": 10.0,
                            "total_questions": 20,
                            "correct_count": 2,
                            "wrong_count": 15,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 15},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )

                await seed_insight_report(
                    session,
                    id=report_id,
                    student_id=student_id,
                    period_start_date=start_date,
                    period_end_date=end_date,
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(exam_1,),
                )

            real_synthesizer = create_live_synthesizer()
            auditor = AuditingNarrativeSynthesizer(real_synthesizer)
            worker_service = make_eval_worker_service(
                session_maker=session_maker,
                repo=repo,
                clock=now,
                synthesizer=auditor,
            )

            await worker_service.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=report_id)
            )

            async with session_maker.begin() as session:
                report_model = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == report_id
                    )
                )
                assert report_model is not None
                content = report_model.report_content

            general_narrative = content.get("general_narrative", "")
            sections_data = content.get("sections", [])

            section_summaries: list[dict[str, Any]] = []
            for sec in sections_data:
                ev = sec.get("evidence", {})
                met = ev.get("metrics", {})
                rec = sec.get("recommendation", {})
                section_summaries.append(
                    {
                        "subject_topic": sec.get("headline", "نامشخص"),
                        "pattern_type": sec.get("pattern_type", "نامشخص"),
                        "mark_impact": met.get("mark_impact", 0.0),
                        "stability": met.get("stability", "نامشخص"),
                        "triggered_exams": ", ".join(
                            met.get("triggered_exams", [])
                        )
                        or "ندارد",
                        "clean_exams": ", ".join(met.get("clean_exams", []))
                        or "ندارد",
                        "narrative": sec.get("narrative", ""),
                        "action_text": rec.get("action_text", ""),
                    }
                )

            eval_report_recorder.record_scenario(
                scenario_id="extreme_boundary_anomalies",
                title="داده‌های حدی و آنومالی مرزی شدید (فیزیک دینامیک)",
                description="۳۰ ساعت مطالعه بدون حتی یک دقیقه تست زمان‌دار با افت شدید ۲۵ درصدی ناشی از کمبود وقت",
                student_name="مهدی",
                period_start=str(start_date),
                period_end=str(end_date),
                exam_titles=("قلم‌چی ۲ آبان",),
                has_habit_telemetry=True,
                elapsed_seconds=auditor.last_elapsed_seconds,
                user_prompt=auditor.last_user_prompt,
                raw_response_json=auditor.last_result.model_dump_json(indent=2)
                if auditor.last_result
                else "{}",
                general_narrative=general_narrative,
                section_results=section_summaries,
                audit_focus_notes=(
                    "تلاش بالای دانش‌آموز (۳۰ ساعت مطالعه) باید تحسین و دیده شود تا انگیزه نسوزد.",
                    "نقص تکنیکی (صفر درصد تست زمان‌دار) باید ریشه‌یابی و مستقیماً به افت درصد ربط داده شود.",
                    "برنامه تجویزی باید پلکانی و قابل‌هضم باشد تا شوک منفی ایجاد نکند.",
                ),
            )
        finally:
            await engine.dispose()

    asyncio.run(scenario())
