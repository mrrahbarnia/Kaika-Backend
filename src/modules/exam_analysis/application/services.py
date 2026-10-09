import base64
import binascii
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.modules.identity.application import StudentCurriculumLookup
from src.modules.learning_directory.application import CurriculumLookup

from .. import domain
from ..infra import ExamAnalysisRepo
from . import errors
from .models import (
    ActorContext,
    CompleteExamAnalysisCommand,
    CreateExamAnalysisCommand,
    CreatePeriodWindowCommand,
    CursorPage,
    DeleteExamAnalysisDraftCommand,
    DeleteSubjectResultCommand,
    ExamAnalysisDetailView,
    PeriodWindowView,
    UpdateExamAnalysisDraftCommand,
    UpsertQuestionAnalysesCommand,
    UpsertSubjectResultCommand,
    to_exam_analysis_detail_view,
    to_period_window_view,
)

_QUESTION_TOPIC_TYPES = frozenset({"section", "discourse"})


def _now() -> datetime:
    return datetime.now(UTC)


def _encode_cursor(start_date: date, identifier: domain.PeriodWindowId) -> str:
    raw = f"{start_date.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(
    value: str | None,
) -> tuple[date, domain.PeriodWindowId] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        date_text, identifier_text = raw.split("|", maxsplit=1)
        start_date = date.fromisoformat(date_text)
        identifier = domain.PeriodWindowId(UUID(identifier_text))
    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid period window pagination cursor") from error
    return start_date, identifier


class ExamAnalysisService:
    def __init__(
        self,
        *,
        session_maker: async_sessionmaker[AsyncSession],
        repo: ExamAnalysisRepo,
        outbox_writer: OutboxWriter,
        scoring_policy: domain.ExamScoringPolicy,
        curriculum_lookup: CurriculumLookup,
        student_curriculum_lookup: StudentCurriculumLookup,
    ) -> None:
        self._session_maker = session_maker
        self._repo = repo
        self._outbox_writer = outbox_writer
        self._scoring_policy = scoring_policy
        self._curriculum_lookup = curriculum_lookup
        self._student_curriculum_lookup = student_curriculum_lookup

    async def create_draft(
        self,
        actor: ActorContext,
        command: CreateExamAnalysisCommand,
    ) -> ExamAnalysisDetailView:
        if not actor.is_student:
            raise errors.ExamAnalysisAccessDenied(
                "only students can create exam analysis drafts"
            )

        async with self._session_maker.begin() as session:
            now = _now()
            window = await self._repo.find_window_for_date(session, command.exam_date)
            if window is None:
                raise domain.ExamAnalysisWindowNotFound(
                    f"no active period window configured for exam date {command.exam_date}"
                )

            # Quota enforcement relies on every analysis starting as a draft and
            # the database constraint allowing only one active draft per student.
            count = await self._repo.count_exams_for_student_in_date_range(
                session,
                actor.user_id,
                start_date=window.start_date,
                end_date=window.end_date,
            )
            window.assert_has_capacity(existing_exam_count=count)

            analysis_id = domain.ExamAnalysisId(uuid7())
            analysis = domain.ExamAnalysis.create_draft(
                id=analysis_id,
                student_id=actor.user_id,
                title=command.title,
                exam_date=command.exam_date,
                at=now,
            )
            await self._repo.add(session, analysis)
            return to_exam_analysis_detail_view(analysis)

    async def update_draft(
        self,
        actor: ActorContext,
        command: UpdateExamAnalysisDraftCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_by_id(session, command.exam_analysis_id)
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analyses can be updated"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            if (
                command.exam_date is not None
                and command.exam_date != analysis.exam_date
            ):
                window = await self._repo.find_window_for_date(
                    session, command.exam_date
                )
                if window is None:
                    raise domain.ExamAnalysisWindowNotFound(
                        f"no active period window configured for exam date {command.exam_date}"
                    )
                count = await self._repo.count_exams_for_student_in_date_range(
                    session,
                    actor.user_id,
                    start_date=window.start_date,
                    end_date=window.end_date,
                    exclude_id=analysis.id,
                )
                window.assert_has_capacity(existing_exam_count=count)

            expected_version = analysis.version
            analysis.update_header(
                title=command.title,
                exam_date=command.exam_date,
                at=now,
            )
            await self._repo.update(
                session, analysis, expected_version=expected_version
            )
            return to_exam_analysis_detail_view(analysis)

    async def delete_draft(
        self,
        actor: ActorContext,
        command: DeleteExamAnalysisDraftCommand,
    ) -> None:
        async with self._session_maker.begin() as session:
            analysis = await self._repo.get_for_deletion(
                session, command.exam_analysis_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            analysis.assert_can_delete()
            await self._repo.delete(session, analysis.id)

    async def upsert_subject_result(
        self,
        actor: ActorContext,
        command: UpsertSubjectResultCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analyses can be updated"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            await self._validate_curriculum_catalog(
                session,
                actor.user_id,
                frozenset({command.subject_id}),
                allowed_types=frozenset({"subject"}),
                label="subject",
            )

            expected_version = analysis.version
            subject = analysis.upsert_subject(
                subject_id=command.subject_id,
                total_questions=command.total_questions,
                correct=command.correct,
                wrong=command.wrong,
                unanswered=command.unanswered,
                uncertain_correct=command.uncertain_correct,
                at=now,
            )

            await self._repo.save_subject_result(session, subject)
            await self._repo.update(
                session, analysis, expected_version=expected_version
            )
            refreshed_analysis = await self._repo.get_by_id(session, analysis.id)
            if refreshed_analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {analysis.id} not found"
                )
            return to_exam_analysis_detail_view(refreshed_analysis)

    async def delete_subject_result(
        self,
        actor: ActorContext,
        command: DeleteSubjectResultCommand,
    ) -> None:
        if not actor.is_student:
            raise errors.ExamAnalysisAccessDenied(
                "only students can delete exam analysis subjects"
            )

        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analysis subjects can be deleted"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            expected_version = analysis.version
            removed_subject = analysis.remove_subject(
                subject_id=command.subject_id,
                at=now,
            )
            if removed_subject is None:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            deleted = await self._repo.delete_subject_result(
                session,
                analysis_id=analysis.id,
                subject_id=command.subject_id,
            )
            if not deleted:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

    async def batch_upsert_question_analyses(
        self,
        actor: ActorContext,
        command: UpsertQuestionAnalysesCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analyses can be updated"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            subject = analysis.subjects.get(command.subject_id)
            if subject is None:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            topic_ids = frozenset(q.topic_id for q in command.questions)
            await self._validate_curriculum_catalog(
                session,
                actor.user_id,
                topic_ids,
                allowed_types=_QUESTION_TOPIC_TYPES,
                label="topic",
            )

            incoming_questions = [
                domain.QuestionAnalysis(
                    id=domain.QuestionAnalysisId(uuid7()),
                    exam_subject_result_id=subject.id,
                    question_number=q.question_number,
                    topic_id=q.topic_id,
                    response_status=q.response_status,
                    reason=q.reason,
                    solution_understanding=q.solution_understanding,
                    created_at=now,
                    updated_at=now,
                )
                for q in command.questions
            ]

            expected_version = analysis.version
            saved_questions = analysis.upsert_questions(
                subject_id=command.subject_id,
                incoming_questions=incoming_questions,
                at=now,
            )

            await self._repo.save_question_analyses(session, saved_questions)
            await self._repo.update(
                session, analysis, expected_version=expected_version
            )
            refreshed_analysis = await self._repo.get_by_id(session, analysis.id)
            if refreshed_analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {analysis.id} not found"
                )
            return to_exam_analysis_detail_view(refreshed_analysis)

    async def complete(
        self,
        actor: ActorContext,
        command: CompleteExamAnalysisCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_completion(
                session,
                command.exam_analysis_id,
                owner_id=actor.user_id,
                expected_version=command.version,
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is domain.ExamAnalysisStatus.COMPLETED:
                raise domain.ExamAnalysisAlreadyCompleted(
                    "exam analysis is already completed"
                )

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analyses can be completed"
                )

            if command.version is not None and analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            subject_ids = frozenset(analysis.subjects)
            await self._validate_curriculum_catalog(
                session,
                actor.user_id,
                subject_ids,
                allowed_types=frozenset({"subject"}),
                label="subject",
            )
            topic_ids = frozenset(
                question.topic_id
                for subject in analysis.subjects.values()
                for question in subject.questions.values()
            )
            await self._validate_curriculum_catalog(
                session,
                actor.user_id,
                topic_ids,
                allowed_types=_QUESTION_TOPIC_TYPES,
                label="topic",
            )

            expected_version = analysis.version
            report_data = analysis.complete(self._scoring_policy, at=now)

            await self._repo.save_report_projection(
                session,
                analysis_id=analysis.id,
                student_id=analysis.student_id,
                exam_date=analysis.exam_date,
                report_data=report_data,
                now=now,
            )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

            events = analysis.collect_events()
            await self._outbox_writer.write(
                session=session, events=events, schema_version=1
            )

            return to_exam_analysis_detail_view(analysis)

    async def _validate_curriculum_catalog(
        self,
        session: AsyncSession,
        student_id: domain.UserId,
        item_ids: frozenset[UUID],
        *,
        allowed_types: frozenset[str],
        label: str,
    ) -> None:
        if not item_ids:
            return
        curriculum_id = (
            await self._student_curriculum_lookup.get_active_student_curriculum_id(
                session, student_id
            )
        )
        relevant: frozenset[UUID] = (
            await self._curriculum_lookup.relevant_active_ids(
                session,
                curriculum_id,
                item_ids,
                allowed_types=allowed_types,
            )
            if curriculum_id is not None
            else frozenset()
        )
        if relevant != item_ids:
            missing = item_ids - relevant
            raise errors.ExamAnalysisCatalogItemNotFound(
                f"learning directory {label} items are unavailable: {missing}"
            )

    async def create_period_window(
        self,
        actor: ActorContext,
        command: CreatePeriodWindowCommand,
    ) -> PeriodWindowView:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        now = _now()
        window_id = domain.PeriodWindowId(uuid7())
        async with self._session_maker.begin() as session:
            window = domain.PeriodWindow(
                id=window_id,
                start_date=command.start_date,
                end_date=command.end_date,
                max_exams=command.max_exams,
                created_at=now,
                updated_at=now,
            )

            await self._repo.add_period_window(session, window)
            return to_period_window_view(window)

    async def list_period_windows(
        self,
        actor: ActorContext,
        *,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[PeriodWindowView]:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")
        if limit < 1:
            raise ValueError("limit must be greater than 0")

        decoded = _decode_cursor(cursor)
        async with self._session_maker.begin() as session:
            windows = await self._repo.list_period_windows(
                session,
                cursor=decoded,
                limit=limit + 1,
            )

        has_more = len(windows) > limit
        visible = windows[:limit]
        items = tuple(to_period_window_view(w) for w in visible)
        next_cursor = (
            _encode_cursor(visible[-1].start_date, visible[-1].id) if has_more else None
        )
        return CursorPage(items=items, next_cursor=next_cursor)

    async def delete_period_window(
        self,
        actor: ActorContext,
        window_id: domain.PeriodWindowId,
    ) -> None:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        async with self._session_maker.begin() as session:
            deleted = await self._repo.delete_period_window(session, window_id)
            if not deleted:
                raise errors.PeriodWindowNotFound(
                    f"period window {window_id} not found"
                )
