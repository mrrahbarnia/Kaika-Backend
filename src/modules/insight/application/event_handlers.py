from uuid import uuid4

from src.modules.events import (
    EventHandlerContext,
    register_event,
    register_handler,
)
from src.modules.exam_analysis.domain import ExamAnalysisCompleted
from src.modules.study.domain import StudySessionCompleted
from src.modules.study_planning.domain import (
    BlockKind,
    QuestionMode,
    QuestionReportSubmitted,
    StudyBlockSessionCompleted,
)

from .. import domain
from ..infra import PostgresInsightRepository

register_event(domain.InsightReportAwaitingCounselor)
register_event(domain.InsightReportPublished)
register_event(domain.StudentExamAnalysisNudgeRequested)


@register_handler(StudyBlockSessionCompleted)
async def handle_study_block_session_completed(
    event: StudyBlockSessionCompleted,
    context: EventHandlerContext,
) -> None:
    if event.duration_minutes <= 0:
        return

    handler_name = "insight.handle_study_block_session_completed"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        student_id = domain.UserId(event.student_id)
        catalog_id = domain.CatalogId(event.catalog_id)
        date = event.plan_date
        duration = event.duration_minutes

        study_minutes = duration if event.block_kind is BlockKind.STUDY else 0
        review_minutes = duration if event.block_kind is BlockKind.REVIEW else 0
        video_minutes = duration if event.block_kind is BlockKind.VIDEO else 0

        timed_question_minutes = 0
        practice_question_minutes = 0
        educational_question_minutes = 0
        exam_question_minutes = 0
        question_blocks_executed_count = 0

        if event.block_kind is BlockKind.QUESTIONS:
            question_blocks_executed_count = 1
            if event.question_mode is QuestionMode.TIMED:
                timed_question_minutes = duration
            elif event.question_mode is QuestionMode.PRACTICE:
                practice_question_minutes = duration
            elif event.question_mode is QuestionMode.EDUCATIONAL:
                educational_question_minutes = duration
            elif event.question_mode is QuestionMode.EXAM:
                exam_question_minutes = duration

        await repo.upsert_daily_telemetry(
            session,
            id=domain.DailyTelemetryId(uuid4()),
            student_id=student_id,
            date=date,
            catalog_id=catalog_id,
            planned_minutes=0,
            actual_minutes=duration,
            unplanned_minutes=0,
            study_minutes=study_minutes,
            review_minutes=review_minutes,
            video_minutes=video_minutes,
            timed_question_minutes=timed_question_minutes,
            practice_question_minutes=practice_question_minutes,
            educational_question_minutes=educational_question_minutes,
            exam_question_minutes=exam_question_minutes,
            question_blocks_executed_count=question_blocks_executed_count,
        )

        prescription_type: domain.PrescriptionType | None = None
        if (
            event.block_kind is BlockKind.QUESTIONS
            and event.question_mode is QuestionMode.TIMED
        ):
            prescription_type = domain.PrescriptionType.ADD_TIMED_TESTS
        elif event.block_kind is BlockKind.REVIEW:
            prescription_type = domain.PrescriptionType.INCREASE_REVIEW_DOSAGE

        if prescription_type is not None:
            await repo.increment_prescription_progress(
                session,
                student_id=student_id,
                catalog_id=catalog_id,
                prescription_type=prescription_type,
            )


@register_handler(StudySessionCompleted)
async def handle_study_session_completed(
    event: StudySessionCompleted,
    context: EventHandlerContext,
) -> None:
    if (event.plan_block_id is not None) or (event.started_at is None):
        return

    duration = max(0, int((event.completed_at - event.started_at).total_seconds() / 60))
    if duration <= 0:
        return

    handler_name = "insight.handle_study_session_completed"
    date = event.completed_at.astimezone(domain.TEHRAN).date()
    student_id = domain.UserId(event.user_id)
    catalog_id = (
        domain.CatalogId(event.catalog_id) if event.catalog_id is not None else None
    )

    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.upsert_daily_telemetry(
            session,
            id=domain.DailyTelemetryId(uuid4()),
            student_id=student_id,
            date=date,
            catalog_id=catalog_id,
            planned_minutes=0,
            actual_minutes=duration,
            unplanned_minutes=duration,
            study_minutes=duration,
        )


@register_handler(QuestionReportSubmitted)
async def handle_question_report_submitted(
    event: QuestionReportSubmitted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_question_report_submitted"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        await repo.upsert_block_question_result(
            session,
            block_id=event.block_id,
            student_id=domain.UserId(event.student_id),
            date=event.plan_date,
            catalog_id=domain.CatalogId(event.catalog_id),
            question_mode=event.question_mode.value,
            attempted_count=event.actual_question_count,
            correct_count=event.correct_question_count,
            wrong_count=event.wrong_question_count,
            unanswered_count=event.unanswered_question_count,
        )


@register_handler(ExamAnalysisCompleted)
async def handle_exam_analysis_completed(
    event: ExamAnalysisCompleted,
    context: EventHandlerContext,
) -> None:
    handler_name = "insight.handle_exam_analysis_completed"
    async with context.session_maker.begin() as session:
        repo = PostgresInsightRepository()
        if not await repo.record_receipt(
            session, event_id=event.event_id, handler_name=handler_name
        ):
            return

        exam_date = event.exam_date or event.occurred_at.date()
        subjects_data: list[domain.CompletedExamSubjectDict] = []
        for s in event.subjects:
            reasons_dict: domain.ReasonsCountDict = {}
            for k, v in s.reasons_count.items():
                reason_key = (k.name if hasattr(k, "name") else str(k)).upper()
                if reason_key in domain.ReasonsCountDict.__annotations__:
                    reasons_dict[reason_key] = v  # type: ignore[literal-required]

            subjects_data.append(
                {
                    "subject_id": str(s.subject_id),
                    "score_percentage": s.score_percentage,
                    "total_questions": s.total_questions,
                    "correct_count": s.correct_count,
                    "wrong_count": s.wrong_count,
                    "unanswered_count": s.unanswered_count,
                    "reasons_count": reasons_dict,
                }
            )

        await repo.record_completed_exam(
            session,
            exam_analysis_id=domain.ExamAnalysisId(event.exam_analysis_id),
            student_id=domain.UserId(event.student_id),
            exam_title=event.exam_title,
            exam_date=exam_date,
            subjects=subjects_data,
        )
