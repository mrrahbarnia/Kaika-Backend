"""Slice 4 Dual-Track (SUBJECT + SECTION), ScheduledExam Lookup, Shared Credit, and Backlog Wake-Up E2E tests."""

import asyncio
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.events import EventHandlerContext
from src.modules.exam_analysis import domain as exam_domain
from src.modules.exam_analysis.infra import PostgresScheduledExamScheduleLookup
from src.modules.exam_analysis.infra.db_models import (
    ExamSeasonModel,
    ScheduledExamModel,
    ScheduledExamSubjectModel,
    ScheduledExamSubjectSectionModel,
)
from src.modules.insight import application, domain
from src.modules.insight.application import event_handlers
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    InsightReportModel,
    StudentPatternModel,
    StudentPrescriptionModel,
)
from src.modules.learning_directory.infra import PostgresCatalogItemLookup
from src.modules.study_planning import domain as study_planning_domain

from .support import (
    ContainerEndpoints,
    MockNarrativeSynthesizer,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_empty_report_content,
    make_worker_service,
    seed_insight_report,
    seed_student_account_and_profile,
)

# Real bundled leaf SECTION items belonging to Math (ریاضی) in learning_directory
MATH_SEC_1 = domain.CatalogId(UUID("01a03939-58ce-7182-8113-970d45957c34"))  # مفهوم تابع
MATH_SEC_2 = domain.CatalogId(UUID("01a03939-58cf-7a31-9d81-db70b1da5cdf"))  # انواع تابع
MATH_SEC_3 = domain.CatalogId(UUID("01a03939-58cc-7182-8113-970d45957c33"))  # تعریف مثلثات
MATH_SEC_4 = domain.CatalogId(UUID("01a03939-58cd-7a31-9d81-db70b1da5cde"))  # روابط مثلثاتی


async def _seed_scheduled_exam(
    session: AsyncSession,
    *,
    scheduled_exam_id: exam_domain.ScheduledExamId,
    provider: exam_domain.ExamProvider,
    curriculum_id: UUID,
    exam_season_id: exam_domain.ExamSeasonId,
    exam_date: date,
    subject_id: domain.CatalogId,
    total_questions: int,
    section_ids: tuple[domain.CatalogId, ...],
    at: datetime,
) -> None:
    exam_values: dict[Any, Any] = {
        ScheduledExamModel.id: scheduled_exam_id,
        ScheduledExamModel.provider: provider,
        ScheduledExamModel.curriculum_id: exam_domain.CurriculumId(curriculum_id),
        ScheduledExamModel.exam_season_id: exam_season_id,
        ScheduledExamModel.exam_date: exam_date,
        ScheduledExamModel.created_at: at,
        ScheduledExamModel.updated_at: at,
    }
    await session.execute(sa.insert(ScheduledExamModel).values(exam_values))

    subj_row_id = exam_domain.ScheduledExamSubjectId(uuid4())
    subj_values: dict[Any, Any] = {
        ScheduledExamSubjectModel.id: subj_row_id,
        ScheduledExamSubjectModel.scheduled_exam_id: scheduled_exam_id,
        ScheduledExamSubjectModel.subject_id: exam_domain.SubjectId(
            UUID(str(subject_id))
        ),
        ScheduledExamSubjectModel.total_questions: total_questions,
        ScheduledExamSubjectModel.display_order: 0,
    }
    await session.execute(sa.insert(ScheduledExamSubjectModel).values(subj_values))

    sec_rows: list[dict[Any, Any]] = [
        {
            ScheduledExamSubjectSectionModel.id: (
                exam_domain.ScheduledExamSubjectSectionId(uuid4())
            ),
            ScheduledExamSubjectSectionModel.scheduled_exam_subject_id: subj_row_id,
            ScheduledExamSubjectSectionModel.section_id: exam_domain.SectionId(
                UUID(str(sec_id))
            ),
        }
        for sec_id in section_ids
    ]
    if sec_rows:
        await session.execute(
            sa.insert(ScheduledExamSubjectSectionModel).values(sec_rows)
        )


@pytest.mark.e2e
def test_dual_track_maze_ghalamchi_divergence_shared_credit_and_backlog_wakeup(
    insight_containers: ContainerEndpoints,
) -> None:
    """End-to-end verification of Slice 4 Dual-Track intelligence across two full exam cycles.

    Covers:
    1. PostgresCatalogItemLookup.get_catalog_details_batch resolving authoritative leaf -> SUBJECT root.
    2. PostgresScheduledExamScheduleLookup.get_next_scheduled_exams for dual providers (MAZE & GHALAMCHI).
    3. Leaf SECTION -> SUBJECT telemetry rollup (Track 1) alongside 1:1 leaf matching (Track 2).
    4. Maze/Ghalamchi syllabus divergence (untested section stays ISOLATED with empty clean_exams).
    5. solution_understanding_counts (STILL_NOT_UNDERSTOOD) flowing from ExamAnalysisCompleted to diagnostic_facts.
    6. Top-2 repeating section cap per SUBJECT prioritizing dual-provider repeat, parking rank 3+ & non-repeating
       in DORMANT_BACKLOG with frozen baseline metrics.
    7. Shared Compliance Credit on StudyBlockSessionCompleted (leaf SECTION credits both SECTION & SUBJECT,
       while sibling sections remain isolated) and Voluntary Backlog Completion -> AWAITING_RETEST.
    8. Cycle 2 Deferred Retest Cure (ACTIVE & AWAITING_RETEST -> IMPROVED + SECTION Milestones) and
       Proactive Backlog Wake-Up (DORMANT_BACKLOG -> ACTIVE without duplicate prescriptions).
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis(
            host=insight_containers.redis_host,
            port=insight_containers.redis_port,
        )
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_subject_id, _ = get_official_curriculum_and_subjects()

            t_c1 = datetime(2031, 10, 14, 18, 0, tzinfo=UTC)
            t_c2 = datetime(2031, 10, 28, 18, 0, tzinfo=UTC)
            student_id = domain.UserId(uuid4())
            season_id = exam_domain.ExamSeasonId(uuid4())

            sched_c1_maze = exam_domain.ScheduledExamId(uuid4())
            sched_c1_ghalamchi = exam_domain.ScheduledExamId(uuid4())
            sched_c2_maze = exam_domain.ScheduledExamId(uuid4())
            sched_c2_ghalamchi = exam_domain.ScheduledExamId(uuid4())
            sched_c3_maze = exam_domain.ScheduledExamId(uuid4())

            # 1. Verify learning_directory authoritative subject_id resolution & seed exam schedules
            async with session_maker.begin() as session:
                catalog_lookup = PostgresCatalogItemLookup()
                details = await catalog_lookup.get_catalog_details_batch(
                    session,
                    frozenset(
                        {
                            UUID(str(math_subject_id)),
                            UUID(str(MATH_SEC_1)),
                            UUID(str(MATH_SEC_2)),
                            UUID(str(MATH_SEC_3)),
                            UUID(str(MATH_SEC_4)),
                        }
                    ),
                )
                for sec_id in (MATH_SEC_1, MATH_SEC_2, MATH_SEC_3, MATH_SEC_4):
                    det = details[UUID(str(sec_id))]
                    assert det.subject_id == UUID(str(math_subject_id))
                    assert det.subject_name is not None

                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="پارسا",
                    last_name="شریفی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=t_c1,
                )

                season_values: dict[Any, Any] = {
                    ExamSeasonModel.id: season_id,
                    ExamSeasonModel.kind: exam_domain.ExamSeasonKind.ACADEMIC_YEAR,
                    ExamSeasonModel.jalali_year: 1448,
                    ExamSeasonModel.is_active: False,
                    ExamSeasonModel.created_at: t_c1,
                    ExamSeasonModel.updated_at: t_c1,
                }
                await session.execute(sa.insert(ExamSeasonModel).values(season_values))

                # Cycle 1 exams (Oct 1 - Oct 14, 2031)
                await _seed_scheduled_exam(
                    session,
                    scheduled_exam_id=sched_c1_maze,
                    provider=exam_domain.ExamProvider.MAZE,
                    curriculum_id=UUID(str(curriculum_id)),
                    exam_season_id=season_id,
                    exam_date=date(2031, 10, 8),
                    subject_id=math_subject_id,
                    total_questions=20,
                    section_ids=(MATH_SEC_1, MATH_SEC_2, MATH_SEC_3, MATH_SEC_4),
                    at=t_c1,
                )
                await _seed_scheduled_exam(
                    session,
                    scheduled_exam_id=sched_c1_ghalamchi,
                    provider=exam_domain.ExamProvider.GHALAMCHI,
                    curriculum_id=UUID(str(curriculum_id)),
                    exam_season_id=season_id,
                    exam_date=date(2031, 10, 12),
                    subject_id=math_subject_id,
                    total_questions=20,
                    section_ids=(MATH_SEC_2, MATH_SEC_3),
                    at=t_c1,
                )

                # Cycle 2 exams (Oct 15 - Oct 28, 2031):
                # sec_2 repeats in BOTH MAZE & GHALAMCHI (dual-provider repeat -> Rank #1)
                # sec_1 repeats in MAZE (high error rate -> Rank #2)
                # sec_3 repeats in MAZE (lower error rate -> Rank #3 overflow -> DORMANT_BACKLOG)
                # sec_4 does NOT repeat -> DORMANT_BACKLOG
                await _seed_scheduled_exam(
                    session,
                    scheduled_exam_id=sched_c2_maze,
                    provider=exam_domain.ExamProvider.MAZE,
                    curriculum_id=UUID(str(curriculum_id)),
                    exam_season_id=season_id,
                    exam_date=date(2031, 10, 22),
                    subject_id=math_subject_id,
                    total_questions=20,
                    section_ids=(MATH_SEC_1, MATH_SEC_2, MATH_SEC_3),
                    at=t_c1,
                )
                await _seed_scheduled_exam(
                    session,
                    scheduled_exam_id=sched_c2_ghalamchi,
                    provider=exam_domain.ExamProvider.GHALAMCHI,
                    curriculum_id=UUID(str(curriculum_id)),
                    exam_season_id=season_id,
                    exam_date=date(2031, 10, 26),
                    subject_id=math_subject_id,
                    total_questions=20,
                    section_ids=(MATH_SEC_2,),
                    at=t_c1,
                )

                # Cycle 3 recovery exam (Nov 5, 2031) brings back dormant sec_4!
                await _seed_scheduled_exam(
                    session,
                    scheduled_exam_id=sched_c3_maze,
                    provider=exam_domain.ExamProvider.MAZE,
                    curriculum_id=UUID(str(curriculum_id)),
                    exam_season_id=season_id,
                    exam_date=date(2031, 11, 5),
                    subject_id=math_subject_id,
                    total_questions=20,
                    section_ids=(MATH_SEC_4,),
                    at=t_c1,
                )

                # Verify PostgresScheduledExamScheduleLookup directly
                schedule_lookup = PostgresScheduledExamScheduleLookup()
                next_exams = await schedule_lookup.get_next_scheduled_exams(
                    session,
                    curriculum_id=UUID(str(curriculum_id)),
                    exam_season_id=UUID(str(season_id)),
                    providers=frozenset({"maze", "ghalamchi"}),
                    after_date=date(2031, 10, 14),
                )
                assert {sy.scheduled_exam_id for sy in next_exams} == {
                    UUID(str(sched_c2_maze)),
                    UUID(str(sched_c2_ghalamchi)),
                }

            # 2. Seed Cycle 1 leaf SECTION telemetry ONLY (zero direct SUBJECT telemetry rows!)
            repo = PostgresInsightRepository()
            async with session_maker.begin() as session:
                for sec_id in (MATH_SEC_1, MATH_SEC_2, MATH_SEC_3):
                    await repo.upsert_daily_telemetry(
                        session,
                        id=domain.DailyTelemetryId(uuid4()),
                        student_id=student_id,
                        date=date(2031, 10, 4),
                        catalog_id=sec_id,
                        actual_minutes=90,
                        study_minutes=60,
                        review_minutes=20,
                        timed_question_minutes=10,
                        question_blocks_executed_count=1,
                    )
                # sec_4 has 0 review minutes -> triggers EBBINGHAUS_DECAY (INCREASE_REVIEW_DOSAGE)
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=student_id,
                    date=date(2031, 10, 4),
                    catalog_id=MATH_SEC_4,
                    actual_minutes=60,
                    study_minutes=60,
                    review_minutes=0,
                    timed_question_minutes=0,
                    question_blocks_executed_count=1,
                )

            # 3. Dispatch real ExamAnalysisCompleted events for Cycle 1 (Maze & Ghalamchi)
            handler_ctx = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            exam_c1_maze_id = exam_domain.ExamAnalysisId(uuid4())
            exam_c1_ghalamchi_id = exam_domain.ExamAnalysisId(uuid4())

            c1_maze_reasons_subj: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 6,
                exam_domain.QuestionReason.FORGOTTEN: 2,
            }
            c1_sec1_reasons: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 3,
            }
            c1_sec1_understanding: dict[exam_domain.SolutionUnderstanding, int] = {
                exam_domain.SolutionUnderstanding.STILL_NOT_UNDERSTOOD: 2,
                exam_domain.SolutionUnderstanding.UNDERSTOOD_WITH_SOLUTION: 1,
            }
            c1_sec2_reasons: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 2,
            }
            c1_sec2_understanding: dict[exam_domain.SolutionUnderstanding, int] = {
                exam_domain.SolutionUnderstanding.STILL_NOT_UNDERSTOOD: 1,
                exam_domain.SolutionUnderstanding.SELF_UNDERSTOOD: 1,
            }
            c1_sec3_reasons: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 1,
            }
            c1_sec3_understanding: dict[exam_domain.SolutionUnderstanding, int] = {
                exam_domain.SolutionUnderstanding.SELF_UNDERSTOOD: 1,
            }
            c1_sec4_reasons: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.FORGOTTEN: 2,
            }
            c1_sec4_understanding: dict[exam_domain.SolutionUnderstanding, int] = {
                exam_domain.SolutionUnderstanding.UNDERSTOOD_WITH_SOLUTION: 2,
            }

            await event_handlers.handle_exam_analysis_completed(
                exam_domain.ExamAnalysisCompleted(
                    exam_analysis_id=exam_c1_maze_id,
                    student_id=exam_domain.UserId(UUID(str(student_id))),
                    scheduled_exam_id=sched_c1_maze,
                    provider=exam_domain.ExamProvider.MAZE,
                    curriculum_id=exam_domain.CurriculumId(UUID(str(curriculum_id))),
                    exam_season_id=season_id,
                    exam_title="آزمون ماز ۱۶ مهر",
                    exam_date=date(2031, 10, 8),
                    subjects=(
                        exam_domain.ExamSubjectScorePayload(
                            subject_id=exam_domain.SubjectId(
                                UUID(str(math_subject_id))
                            ),
                            score_percentage=40.0,
                            total_questions=20,
                            correct_count=10,
                            wrong_count=8,
                            unanswered_count=2,
                            reasons_count=c1_maze_reasons_subj,
                            tested_section_ids=(
                                exam_domain.SectionId(UUID(str(MATH_SEC_1))),
                                exam_domain.SectionId(UUID(str(MATH_SEC_2))),
                                exam_domain.SectionId(UUID(str(MATH_SEC_3))),
                                exam_domain.SectionId(UUID(str(MATH_SEC_4))),
                            ),
                            sections=(
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_1))
                                    ),
                                    wrong_count=3,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c1_sec1_reasons,
                                    solution_understanding_counts=c1_sec1_understanding,
                                ),
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_2))
                                    ),
                                    wrong_count=2,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c1_sec2_reasons,
                                    solution_understanding_counts=c1_sec2_understanding,
                                ),
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_3))
                                    ),
                                    wrong_count=1,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c1_sec3_reasons,
                                    solution_understanding_counts=c1_sec3_understanding,
                                ),
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_4))
                                    ),
                                    wrong_count=2,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c1_sec4_reasons,
                                    solution_understanding_counts=c1_sec4_understanding,
                                ),
                            ),
                        ),
                    ),
                ),
                handler_ctx,
            )

            c1_ghalamchi_reasons_subj: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 3,
            }
            await event_handlers.handle_exam_analysis_completed(
                exam_domain.ExamAnalysisCompleted(
                    exam_analysis_id=exam_c1_ghalamchi_id,
                    student_id=exam_domain.UserId(UUID(str(student_id))),
                    scheduled_exam_id=sched_c1_ghalamchi,
                    provider=exam_domain.ExamProvider.GHALAMCHI,
                    curriculum_id=exam_domain.CurriculumId(UUID(str(curriculum_id))),
                    exam_season_id=season_id,
                    exam_title="آزمون قلم‌چی ۲۰ مهر",
                    exam_date=date(2031, 10, 12),
                    subjects=(
                        exam_domain.ExamSubjectScorePayload(
                            subject_id=exam_domain.SubjectId(
                                UUID(str(math_subject_id))
                            ),
                            score_percentage=60.0,
                            total_questions=20,
                            correct_count=14,
                            wrong_count=4,
                            unanswered_count=2,
                            reasons_count=c1_ghalamchi_reasons_subj,
                            tested_section_ids=(
                                exam_domain.SectionId(UUID(str(MATH_SEC_2))),
                                exam_domain.SectionId(UUID(str(MATH_SEC_3))),
                            ),
                            sections=(
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_2))
                                    ),
                                    wrong_count=2,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c1_sec2_reasons,
                                    solution_understanding_counts=c1_sec2_understanding,
                                ),
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_3))
                                    ),
                                    wrong_count=1,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c1_sec3_reasons,
                                    solution_understanding_counts=c1_sec3_understanding,
                                ),
                            ),
                        ),
                    ),
                ),
                handler_ctx,
            )

            # 4. Seed Cycle 1 Report & Run Dual-Track Signal Prep + Synthesis
            c1_report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=c1_report_id,
                    student_id=student_id,
                    period_start_date=date(2031, 10, 1),
                    period_end_date=date(2031, 10, 14),
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(
                        domain.ExamAnalysisId(UUID(str(exam_c1_maze_id))),
                        domain.ExamAnalysisId(UUID(str(exam_c1_ghalamchi_id))),
                    ),
                )

            worker_c1 = make_worker_service(
                session_maker, repo, t_c1, synthesizer=MockNarrativeSynthesizer()
            )
            prepared_c1 = await worker_c1.prepare_report_signals(c1_report_id)

            # Verify Maze/Ghalamchi divergence on sec_1: NOT falsely marked clean on Ghalamchi!
            sec1_sig = next(
                s for s in prepared_c1.detected_signals if s.catalog_id == MATH_SEC_1
            )
            assert sec1_sig.stability is domain.PatternStability.ISOLATED
            assert sec1_sig.clean_exams == ()
            assert sec1_sig.diagnostic_facts.get("still_not_understood_count") == 2

            # Verify sec_2 triggered across both exams (PERSISTENT)
            sec2_sig = next(
                s for s in prepared_c1.detected_signals if s.catalog_id == MATH_SEC_2
            )
            assert sec2_sig.stability is domain.PatternStability.PERSISTENT

            # Verify Track 1 (SUBJECT) + Top-2 Track 2 (SECTION) active cards
            subj_cards = [
                s
                for s in prepared_c1.sections
                if s.catalog_scope is domain.CatalogScope.SUBJECT
                and s.category is domain.InsightCategory.BOTTLENECK
            ]
            assert len(subj_cards) == 1
            assert subj_cards[0].catalog_id == math_subject_id
            assert subj_cards[0].pattern_type is domain.PatternType.SPEED_DEFICIT
            assert (
                subj_cards[0].recommendation.prescription_type
                is domain.PrescriptionType.ADD_TIMED_TESTS
            )

            sec_cards = [
                s
                for s in prepared_c1.sections
                if s.catalog_scope is domain.CatalogScope.SECTION
                and s.category is domain.InsightCategory.BOTTLENECK
            ]
            assert [s.catalog_id for s in sec_cards] == [MATH_SEC_2, MATH_SEC_1]
            # sec_2 is dual-provider repeat (both MAZE & GHALAMCHI upcoming)
            sec2_facts = sec_cards[0].evidence.metrics.diagnostic_facts
            assert sec2_facts.get("is_dual_provider_repeat") is True
            sec2_upcoming = sec2_facts.get("upcoming_exam_titles")
            assert isinstance(sec2_upcoming, list) and len(sec2_upcoming) == 2
            assert sec2_facts.get("shared_credit_with_subject") is True

            sec1_facts = sec_cards[1].evidence.metrics.diagnostic_facts
            assert sec1_facts.get("is_dual_provider_repeat") is False
            sec1_upcoming = sec1_facts.get("upcoming_exam_titles")
            assert isinstance(sec1_upcoming, list) and len(sec1_upcoming) == 1
            assert sec1_facts.get("shared_credit_with_subject") is True

            # Verify rank 3 overflow (sec_3) & non-repeating (sec_4) went to backlog
            backlogged_ids = {
                b.signal.catalog_id for b in prepared_c1.backlogged_section_signals
            }
            assert backlogged_ids == {MATH_SEC_3, MATH_SEC_4}

            # Verify all SUBJECT + SECTION cards are grouped inside Math's subject group
            assert len(prepared_c1.subjects) == 1
            assert prepared_c1.subjects[0].subject_id == math_subject_id
            assert len(prepared_c1.subjects[0].sections) == 3

            # Persist Cycle 1 synthesis
            await worker_c1.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=c1_report_id)
            )

            # Inspect persisted prescriptions & frozen baselines
            async with session_maker.begin() as session:
                pat_rows = (
                    await session.scalars(
                        sa.select(StudentPatternModel).where(
                            StudentPatternModel.student_id == student_id
                        )
                    )
                ).all()
                pat_by_catalog: dict[domain.CatalogId, StudentPatternModel] = {
                    p.catalog_id: p for p in pat_rows
                }
                assert pat_by_catalog[math_subject_id].catalog_scope is (
                    domain.CatalogScope.SUBJECT
                )
                for sec_id in (MATH_SEC_1, MATH_SEC_2, MATH_SEC_3, MATH_SEC_4):
                    assert pat_by_catalog[sec_id].catalog_scope is (
                        domain.CatalogScope.SECTION
                    )
                    assert pat_by_catalog[sec_id].subject_id == math_subject_id

                pat_id_to_catalog: dict[domain.PatternTrackerId, domain.CatalogId] = {
                    p.id: p.catalog_id for p in pat_rows
                }
                presc_rows = (
                    await session.scalars(
                        sa.select(StudentPrescriptionModel).where(
                            StudentPrescriptionModel.pattern_id.in_(
                                pat_id_to_catalog.keys()
                            )
                        )
                    )
                ).all()
                presc_by_catalog: dict[domain.CatalogId, StudentPrescriptionModel] = {
                    pat_id_to_catalog[pr.pattern_id]: pr for pr in presc_rows
                }

                p_math = presc_by_catalog[math_subject_id]
                p_sec1 = presc_by_catalog[MATH_SEC_1]
                p_sec2 = presc_by_catalog[MATH_SEC_2]
                p_sec3 = presc_by_catalog[MATH_SEC_3]
                p_sec4 = presc_by_catalog[MATH_SEC_4]

                assert p_math.activation_status is (
                    domain.PrescriptionActivationStatus.ACTIVE
                )
                assert p_sec1.activation_status is (
                    domain.PrescriptionActivationStatus.ACTIVE
                )
                assert p_sec2.activation_status is (
                    domain.PrescriptionActivationStatus.ACTIVE
                )
                assert p_sec3.activation_status is (
                    domain.PrescriptionActivationStatus.DORMANT_BACKLOG
                )
                assert p_sec4.activation_status is (
                    domain.PrescriptionActivationStatus.DORMANT_BACKLOG
                )
                assert p_sec4.baseline_error_count == 2
                assert p_sec4.baseline_error_rate == pytest.approx(0.10, abs=1e-4)

                shared_credit_minutes = max(p_math.target_minutes, p_sec2.target_minutes)
                sec3_target_minutes = p_sec3.target_minutes
                sec4_prescription_id = p_sec4.id
                sec4_pattern_id = p_sec4.pattern_id

            # 5. Shared Compliance Credit: study leaf sec_2 -> credits BOTH sec_2 AND math SUBJECT!
            await event_handlers.handle_study_block_session_completed(
                study_planning_domain.StudyBlockSessionCompleted(
                    session_id=study_planning_domain.SessionId(uuid4()),
                    plan_id=study_planning_domain.PlanId(uuid4()),
                    block_id=study_planning_domain.PlanBlockId(uuid4()),
                    student_id=study_planning_domain.StudentId(UUID(str(student_id))),
                    plan_date=date(2031, 10, 18),
                    catalog_id=study_planning_domain.CatalogId(UUID(str(MATH_SEC_2))),
                    block_kind=study_planning_domain.BlockKind.QUESTIONS,
                    question_mode=study_planning_domain.QuestionMode.TIMED,
                    duration_minutes=shared_credit_minutes,
                    occurred_at=datetime(2031, 10, 18, 12, 0, tzinfo=UTC),
                ),
                handler_ctx,
            )

            async with session_maker.begin() as session:
                refreshed_prescs = (
                    await session.scalars(
                        sa.select(StudentPrescriptionModel).where(
                            StudentPrescriptionModel.pattern_id.in_(
                                pat_id_to_catalog.keys()
                            )
                        )
                    )
                ).all()
                refreshed_by_cat: dict[domain.CatalogId, StudentPrescriptionModel] = {
                    pat_id_to_catalog[pr.pattern_id]: pr for pr in refreshed_prescs
                }
                assert (
                    refreshed_by_cat[MATH_SEC_2].compliance_status
                    is domain.ComplianceStatus.COMPLIED
                )
                assert (
                    refreshed_by_cat[math_subject_id].compliance_status
                    is domain.ComplianceStatus.COMPLIED
                )
                # Sibling isolation: sec_1 and sec_3 did NOT receive credit for studying sec_2
                assert refreshed_by_cat[MATH_SEC_1].current_completed_minutes == 0
                assert refreshed_by_cat[MATH_SEC_3].current_completed_minutes == 0

            # 6. Voluntary Backlog Completion: student studies DORMANT_BACKLOG sec_3 -> AWAITING_RETEST!
            await event_handlers.handle_study_block_session_completed(
                study_planning_domain.StudyBlockSessionCompleted(
                    session_id=study_planning_domain.SessionId(uuid4()),
                    plan_id=study_planning_domain.PlanId(uuid4()),
                    block_id=study_planning_domain.PlanBlockId(uuid4()),
                    student_id=study_planning_domain.StudentId(UUID(str(student_id))),
                    plan_date=date(2031, 10, 19),
                    catalog_id=study_planning_domain.CatalogId(UUID(str(MATH_SEC_3))),
                    block_kind=study_planning_domain.BlockKind.QUESTIONS,
                    question_mode=study_planning_domain.QuestionMode.TIMED,
                    duration_minutes=sec3_target_minutes,
                    occurred_at=datetime(2031, 10, 19, 12, 0, tzinfo=UTC),
                ),
                handler_ctx,
            )

            async with session_maker.begin() as session:
                p_sec3_after = await session.scalar(
                    sa.select(StudentPrescriptionModel).where(
                        StudentPrescriptionModel.id == p_sec3.id
                    )
                )
                assert p_sec3_after is not None
                assert (
                    p_sec3_after.compliance_status is domain.ComplianceStatus.COMPLIED
                )
                assert (
                    p_sec3_after.activation_status
                    is domain.PrescriptionActivationStatus.AWAITING_RETEST
                )

            # 7. Cycle 2 Exam (Oct 22, 2031): sec_2 & sec_3 are CLEAN (cured!), sec_1 still has errors,
            #    sec_4 is UNTESTED in Cycle 2 but enters Cycle 3 recovery exam (Nov 5, 2031)!
            exam_c2_maze_id = exam_domain.ExamAnalysisId(uuid4())
            c2_reasons: dict[exam_domain.QuestionReason, int] = {
                exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 2,
            }
            c2_understanding: dict[exam_domain.SolutionUnderstanding, int] = {
                exam_domain.SolutionUnderstanding.UNDERSTOOD_WITH_SOLUTION: 2,
            }
            await event_handlers.handle_exam_analysis_completed(
                exam_domain.ExamAnalysisCompleted(
                    exam_analysis_id=exam_c2_maze_id,
                    student_id=exam_domain.UserId(UUID(str(student_id))),
                    scheduled_exam_id=sched_c2_maze,
                    provider=exam_domain.ExamProvider.MAZE,
                    curriculum_id=exam_domain.CurriculumId(UUID(str(curriculum_id))),
                    exam_season_id=season_id,
                    exam_title="آزمون ماز ۳۰ مهر",
                    exam_date=date(2031, 10, 22),
                    subjects=(
                        exam_domain.ExamSubjectScorePayload(
                            subject_id=exam_domain.SubjectId(
                                UUID(str(math_subject_id))
                            ),
                            score_percentage=70.0,
                            total_questions=20,
                            correct_count=15,
                            wrong_count=3,
                            unanswered_count=2,
                            reasons_count=c2_reasons,
                            tested_section_ids=(
                                exam_domain.SectionId(UUID(str(MATH_SEC_1))),
                                exam_domain.SectionId(UUID(str(MATH_SEC_2))),
                                exam_domain.SectionId(UUID(str(MATH_SEC_3))),
                            ),
                            sections=(
                                exam_domain.ExamSectionReasonsPayload(
                                    section_id=exam_domain.SectionId(
                                        UUID(str(MATH_SEC_1))
                                    ),
                                    wrong_count=2,
                                    unanswered_count=0,
                                    uncertain_correct_count=0,
                                    reasons_count=c2_reasons,
                                    solution_understanding_counts=c2_understanding,
                                ),
                            ),
                        ),
                    ),
                ),
                handler_ctx,
            )

            c2_report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=c2_report_id,
                    student_id=student_id,
                    period_start_date=date(2031, 10, 15),
                    period_end_date=date(2031, 10, 28),
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=True),
                    has_habit_telemetry=True,
                    exam_analysis_ids=(
                        domain.ExamAnalysisId(UUID(str(exam_c2_maze_id))),
                    ),
                )

            worker_c2 = make_worker_service(
                session_maker, repo, t_c2, synthesizer=MockNarrativeSynthesizer()
            )
            await worker_c2.synthesize_report_narrative(
                application.SynthesizeReportNarrativeCommand(report_id=c2_report_id)
            )

            # 8. Verify Cycle 2 Clinical Outcomes, SECTION Milestones, and Proactive Backlog Wake-Up
            async with session_maker.begin() as session:
                # sec_2 (ACTIVE -> COMPLETED -> tested clean) = IMPROVED
                p_sec2_final = await session.scalar(
                    sa.select(StudentPrescriptionModel).where(
                        StudentPrescriptionModel.id == p_sec2.id
                    )
                )
                assert p_sec2_final is not None
                assert p_sec2_final.outcome_status is domain.OutcomeStatus.IMPROVED

                # sec_3 (DORMANT_BACKLOG -> AWAITING_RETEST -> tested clean) = IMPROVED
                p_sec3_final = await session.scalar(
                    sa.select(StudentPrescriptionModel).where(
                        StudentPrescriptionModel.id == p_sec3.id
                    )
                )
                assert p_sec3_final is not None
                assert p_sec3_final.outcome_status is domain.OutcomeStatus.IMPROVED

                # sec_4 (DORMANT_BACKLOG -> untested in Cycle 2 -> entering Cycle 3 recovery exam):
                # Woken up to ACTIVE, still PENDING (never expired!), zero duplicate prescription rows!
                sec4_prescs = (
                    await session.scalars(
                        sa.select(StudentPrescriptionModel).where(
                            StudentPrescriptionModel.pattern_id == sec4_pattern_id
                        )
                    )
                ).all()
                assert len(sec4_prescs) == 1
                assert sec4_prescs[0].id == sec4_prescription_id
                assert (
                    sec4_prescs[0].compliance_status is domain.ComplianceStatus.PENDING
                )
                assert (
                    sec4_prescs[0].activation_status
                    is domain.PrescriptionActivationStatus.ACTIVE
                )

                # Inspect persisted Cycle 2 report JSON
                c2_report_row = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.id == c2_report_id
                    )
                )
                assert c2_report_row is not None
                c2_sections: list[domain.ReportSectionDict] = list(
                    c2_report_row.report_content["sections"]
                )

                # Verify SECTION milestones emitted for cured sec_2 and sec_3
                milestone_catalogs = {
                    s["catalog_id"]
                    for s in c2_sections
                    if s["category"]
                    == domain.InsightCategory.PRESCRIPTION_MILESTONE.value
                    and s["catalog_scope"] == domain.CatalogScope.SECTION.value
                }
                assert {str(MATH_SEC_2), str(MATH_SEC_3)}.issubset(milestone_catalogs)

                # Verify Proactive Backlog Wake-Up card emitted for sec_4
                wakeup_cards = [
                    s
                    for s in c2_sections
                    if s["catalog_id"] == str(MATH_SEC_4)
                    and str(s["section_id"]).startswith("wakeup_sec_")
                ]
                assert len(wakeup_cards) == 1
                wakeup_facts = wakeup_cards[0]["evidence"]["metrics"][
                    "diagnostic_facts"
                ]
                assert wakeup_facts.get("is_backlog_wakeup") is True
                wakeup_upcoming = wakeup_facts.get("upcoming_exam_titles")
                assert isinstance(wakeup_upcoming, list) and len(wakeup_upcoming) == 1
        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_active_provider_inference_survives_long_break_and_drops_after_two_missed_exams(
    insight_containers: ContainerEndpoints,
) -> None:
    """Verifies schedule-aware active provider inference (K=2 scheduled exams per provider).

    1. 45-day provider break survival: Ghalamchi pauses 45 days (Oct 1 -> Nov 16) while
       student takes Maze on Nov 12; Ghalamchi stays active and its Nov 16 syllabus keeps
       MATH_SEC_1 ACTIVE.
    2. 1 missed exam tolerance: Student skips Ghalamchi Nov 16 exam; in Cycle 2 (Nov 28),
       1 of the last 2 Ghalamchi exams was completed, so Ghalamchi stays active and its
       Dec 2 syllabus keeps MATH_SEC_2 ACTIVE.
    3. Drop after 2 consecutive missed exams: Student skips Ghalamchi Dec 2 exam too; in
       Cycle 3 (Dec 12), 0 of the last 2 Ghalamchi exams were completed, so Ghalamchi is
       dropped and MATH_SEC_3 (only in Ghalamchi Dec 18) parks in DORMANT_BACKLOG.
    """
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis(
            host=insight_containers.redis_host,
            port=insight_containers.redis_port,
        )
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_subject_id, _ = get_official_curriculum_and_subjects()

            t_c1 = datetime(2032, 11, 14, 18, 0, tzinfo=UTC)
            t_c2 = datetime(2032, 11, 28, 18, 0, tzinfo=UTC)
            t_c3 = datetime(2032, 12, 12, 18, 0, tzinfo=UTC)

            student_id = domain.UserId(uuid4())
            season_id = exam_domain.ExamSeasonId(uuid4())

            sched_g0 = exam_domain.ScheduledExamId(uuid4())
            sched_g1 = exam_domain.ScheduledExamId(uuid4())
            sched_g2 = exam_domain.ScheduledExamId(uuid4())
            sched_g3 = exam_domain.ScheduledExamId(uuid4())

            sched_m1 = exam_domain.ScheduledExamId(uuid4())
            sched_m2 = exam_domain.ScheduledExamId(uuid4())
            sched_m3 = exam_domain.ScheduledExamId(uuid4())
            sched_m4 = exam_domain.ScheduledExamId(uuid4())

            async with session_maker.begin() as session:
                await seed_student_account_and_profile(
                    session,
                    student_id=student_id,
                    curriculum_id=curriculum_id,
                    first_name="سارا",
                    last_name="کاظمی",
                    phone_number=f"+98912{uuid4().int % 10000000:07d}",
                    at=t_c1,
                )

                season_values: dict[Any, Any] = {
                    ExamSeasonModel.id: season_id,
                    ExamSeasonModel.kind: exam_domain.ExamSeasonKind.ACADEMIC_YEAR,
                    ExamSeasonModel.jalali_year: 1449,
                    ExamSeasonModel.is_active: False,
                    ExamSeasonModel.created_at: t_c1,
                    ExamSeasonModel.updated_at: t_c1,
                }
                await session.execute(sa.insert(ExamSeasonModel).values(season_values))

                # Ghalamchi schedule with a 46-day break (Oct 1 -> Nov 16)
                ghalamchi_schedule: tuple[
                    tuple[
                        exam_domain.ScheduledExamId,
                        date,
                        tuple[domain.CatalogId, ...],
                    ],
                    ...,
                ] = (
                    (sched_g0, date(2032, 10, 1), (MATH_SEC_4,)),
                    (sched_g1, date(2032, 11, 16), (MATH_SEC_1,)),
                    (sched_g2, date(2032, 12, 2), (MATH_SEC_2,)),
                    (sched_g3, date(2032, 12, 18), (MATH_SEC_3,)),
                )
                for sched_id, exam_dt, sec_ids in ghalamchi_schedule:
                    await _seed_scheduled_exam(
                        session,
                        scheduled_exam_id=sched_id,
                        provider=exam_domain.ExamProvider.GHALAMCHI,
                        curriculum_id=UUID(str(curriculum_id)),
                        exam_season_id=season_id,
                        exam_date=exam_dt,
                        subject_id=math_subject_id,
                        total_questions=20,
                        section_ids=sec_ids,
                        at=t_c1,
                    )

                # Maze schedule (each next Maze exam intentionally omits the previous
                # cycle's weak section so only Ghalamchi's syllabus can mark it repeating)
                maze_schedule: tuple[
                    tuple[
                        exam_domain.ScheduledExamId,
                        date,
                        tuple[domain.CatalogId, ...],
                    ],
                    ...,
                ] = (
                    (sched_m1, date(2032, 11, 12), (MATH_SEC_1, MATH_SEC_4)),
                    (sched_m2, date(2032, 11, 26), (MATH_SEC_2, MATH_SEC_4)),
                    (sched_m3, date(2032, 12, 10), (MATH_SEC_3, MATH_SEC_4)),
                    (sched_m4, date(2032, 12, 24), (MATH_SEC_4,)),
                )
                for sched_id, exam_dt, sec_ids in maze_schedule:
                    await _seed_scheduled_exam(
                        session,
                        scheduled_exam_id=sched_id,
                        provider=exam_domain.ExamProvider.MAZE,
                        curriculum_id=UUID(str(curriculum_id)),
                        exam_season_id=season_id,
                        exam_date=exam_dt,
                        subject_id=math_subject_id,
                        total_questions=20,
                        section_ids=sec_ids,
                        at=t_c1,
                    )

                # Verify PostgresScheduledExamScheduleLookup.get_recent_scheduled_exam_ids_per_provider directly
                schedule_lookup = PostgresScheduledExamScheduleLookup()
                recent_at_c1 = (
                    await schedule_lookup.get_recent_scheduled_exam_ids_per_provider(
                        session,
                        curriculum_id=UUID(str(curriculum_id)),
                        exam_season_id=UUID(str(season_id)),
                        up_to_date=date(2032, 11, 14),
                        limit_per_provider=domain.ACTIVE_PROVIDER_RECENT_EXAMS_LOOKBACK,
                    )
                )
                assert recent_at_c1["ghalamchi"] == frozenset({UUID(str(sched_g0))})
                assert recent_at_c1["maze"] == frozenset({UUID(str(sched_m1))})

                recent_at_c2 = (
                    await schedule_lookup.get_recent_scheduled_exam_ids_per_provider(
                        session,
                        curriculum_id=UUID(str(curriculum_id)),
                        exam_season_id=UUID(str(season_id)),
                        up_to_date=date(2032, 11, 28),
                        limit_per_provider=domain.ACTIVE_PROVIDER_RECENT_EXAMS_LOOKBACK,
                    )
                )
                assert recent_at_c2["ghalamchi"] == frozenset(
                    {UUID(str(sched_g0)), UUID(str(sched_g1))}
                )

                recent_at_c3 = (
                    await schedule_lookup.get_recent_scheduled_exam_ids_per_provider(
                        session,
                        curriculum_id=UUID(str(curriculum_id)),
                        exam_season_id=UUID(str(season_id)),
                        up_to_date=date(2032, 12, 12),
                        limit_per_provider=domain.ACTIVE_PROVIDER_RECENT_EXAMS_LOOKBACK,
                    )
                )
                assert recent_at_c3["ghalamchi"] == frozenset(
                    {UUID(str(sched_g1)), UUID(str(sched_g2))}
                )

            handler_ctx = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            repo = PostgresInsightRepository()

            # Pre-break Ghalamchi exam (Oct 1, 2032) completed by student
            empty_reasons: dict[exam_domain.QuestionReason, int] = {}
            await event_handlers.handle_exam_analysis_completed(
                exam_domain.ExamAnalysisCompleted(
                    exam_analysis_id=exam_domain.ExamAnalysisId(uuid4()),
                    student_id=exam_domain.UserId(UUID(str(student_id))),
                    scheduled_exam_id=sched_g0,
                    provider=exam_domain.ExamProvider.GHALAMCHI,
                    curriculum_id=exam_domain.CurriculumId(UUID(str(curriculum_id))),
                    exam_season_id=season_id,
                    exam_title=exam_domain.format_exam_title(
                        exam_domain.ExamProvider.GHALAMCHI, date(2032, 10, 1)
                    ),
                    exam_date=date(2032, 10, 1),
                    subjects=(
                        exam_domain.ExamSubjectScorePayload(
                            subject_id=exam_domain.SubjectId(
                                UUID(str(math_subject_id))
                            ),
                            score_percentage=70.0,
                            total_questions=20,
                            correct_count=14,
                            wrong_count=0,
                            unanswered_count=6,
                            reasons_count=empty_reasons,
                            tested_section_ids=(
                                exam_domain.SectionId(UUID(str(MATH_SEC_4))),
                            ),
                            sections=(),
                        ),
                    ),
                ),
                handler_ctx,
            )

            async def _complete_maze_exam_with_section_error(
                *,
                scheduled_exam_id: exam_domain.ScheduledExamId,
                exam_date: date,
                weak_section_id: domain.CatalogId,
            ) -> domain.ExamAnalysisId:
                exam_id = exam_domain.ExamAnalysisId(uuid4())
                subj_reasons: dict[exam_domain.QuestionReason, int] = {
                    exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 3,
                }
                sec_reasons: dict[exam_domain.QuestionReason, int] = {
                    exam_domain.QuestionReason.POOR_TIME_MANAGEMENT: 3,
                }
                sec_understanding: dict[exam_domain.SolutionUnderstanding, int] = {
                    exam_domain.SolutionUnderstanding.SELF_UNDERSTOOD: 3,
                }
                await event_handlers.handle_exam_analysis_completed(
                    exam_domain.ExamAnalysisCompleted(
                        exam_analysis_id=exam_id,
                        student_id=exam_domain.UserId(UUID(str(student_id))),
                        scheduled_exam_id=scheduled_exam_id,
                        provider=exam_domain.ExamProvider.MAZE,
                        curriculum_id=exam_domain.CurriculumId(
                            UUID(str(curriculum_id))
                        ),
                        exam_season_id=season_id,
                        exam_title=exam_domain.format_exam_title(
                            exam_domain.ExamProvider.MAZE, exam_date
                        ),
                        exam_date=exam_date,
                        subjects=(
                            exam_domain.ExamSubjectScorePayload(
                                subject_id=exam_domain.SubjectId(
                                    UUID(str(math_subject_id))
                                ),
                                score_percentage=55.0,
                                total_questions=20,
                                correct_count=12,
                                wrong_count=3,
                                unanswered_count=5,
                                reasons_count=subj_reasons,
                                tested_section_ids=(
                                    exam_domain.SectionId(UUID(str(weak_section_id))),
                                    exam_domain.SectionId(UUID(str(MATH_SEC_4))),
                                ),
                                sections=(
                                    exam_domain.ExamSectionReasonsPayload(
                                        section_id=exam_domain.SectionId(
                                            UUID(str(weak_section_id))
                                        ),
                                        wrong_count=3,
                                        unanswered_count=0,
                                        uncertain_correct_count=0,
                                        reasons_count=sec_reasons,
                                        solution_understanding_counts=sec_understanding,
                                    ),
                                ),
                            ),
                        ),
                    ),
                    handler_ctx,
                )
                return domain.ExamAnalysisId(UUID(str(exam_id)))

            # Cycle 1 (Nov 1 - Nov 14): 44 days after Ghalamchi Oct 1 -> still active!
            m1_id = await _complete_maze_exam_with_section_error(
                scheduled_exam_id=sched_m1,
                exam_date=date(2032, 11, 12),
                weak_section_id=MATH_SEC_1,
            )
            c1_report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=c1_report_id,
                    student_id=student_id,
                    period_start_date=date(2032, 11, 1),
                    period_end_date=date(2032, 11, 14),
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(m1_id,),
                )
            prepared_c1 = await make_worker_service(
                session_maker, repo, t_c1, synthesizer=MockNarrativeSynthesizer()
            ).prepare_report_signals(c1_report_id)

            c1_sec1_cards = [
                s
                for s in prepared_c1.sections
                if s.catalog_scope is domain.CatalogScope.SECTION
                and s.catalog_id == MATH_SEC_1
            ]
            assert len(c1_sec1_cards) == 1
            g1_title = exam_domain.format_exam_title(
                exam_domain.ExamProvider.GHALAMCHI, date(2032, 11, 16)
            )
            assert c1_sec1_cards[0].evidence.metrics.diagnostic_facts.get(
                "upcoming_exam_titles"
            ) == [g1_title]
            assert all(
                b.signal.catalog_id != MATH_SEC_1
                for b in prepared_c1.backlogged_section_signals
            )

            # Cycle 2 (Nov 15 - Nov 28): student skipped Ghalamchi g1 (1 miss) -> still active!
            m2_id = await _complete_maze_exam_with_section_error(
                scheduled_exam_id=sched_m2,
                exam_date=date(2032, 11, 26),
                weak_section_id=MATH_SEC_2,
            )
            c2_report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=c2_report_id,
                    student_id=student_id,
                    period_start_date=date(2032, 11, 15),
                    period_end_date=date(2032, 11, 28),
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(m2_id,),
                )
            prepared_c2 = await make_worker_service(
                session_maker, repo, t_c2, synthesizer=MockNarrativeSynthesizer()
            ).prepare_report_signals(c2_report_id)

            c2_sec2_cards = [
                s
                for s in prepared_c2.sections
                if s.catalog_scope is domain.CatalogScope.SECTION
                and s.catalog_id == MATH_SEC_2
            ]
            assert len(c2_sec2_cards) == 1
            g2_title = exam_domain.format_exam_title(
                exam_domain.ExamProvider.GHALAMCHI, date(2032, 12, 2)
            )
            assert c2_sec2_cards[0].evidence.metrics.diagnostic_facts.get(
                "upcoming_exam_titles"
            ) == [g2_title]

            # Cycle 3 (Nov 29 - Dec 12): student skipped Ghalamchi g2 too (2 misses) -> dropped!
            m3_id = await _complete_maze_exam_with_section_error(
                scheduled_exam_id=sched_m3,
                exam_date=date(2032, 12, 10),
                weak_section_id=MATH_SEC_3,
            )
            c3_report_id = domain.InsightReportId(uuid4())
            async with session_maker.begin() as session:
                await seed_insight_report(
                    session,
                    id=c3_report_id,
                    student_id=student_id,
                    period_start_date=date(2032, 11, 29),
                    period_end_date=date(2032, 12, 12),
                    status=domain.InsightReportStatus.GENERATING,
                    report_content=make_empty_report_content(has_habit=False),
                    has_habit_telemetry=False,
                    exam_analysis_ids=(m3_id,),
                )
            prepared_c3 = await make_worker_service(
                session_maker, repo, t_c3, synthesizer=MockNarrativeSynthesizer()
            ).prepare_report_signals(c3_report_id)

            c3_sec3_cards = [
                s
                for s in prepared_c3.sections
                if s.catalog_scope is domain.CatalogScope.SECTION
                and s.catalog_id == MATH_SEC_3
            ]
            assert c3_sec3_cards == []
            assert any(
                b.signal.catalog_id == MATH_SEC_3
                for b in prepared_c3.backlogged_section_signals
            )
        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())
