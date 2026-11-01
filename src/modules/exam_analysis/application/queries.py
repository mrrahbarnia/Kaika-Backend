import base64
import binascii
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter

from .. import domain
from ..infra import ExamAnalysisRepo
from ..infra.repository import (
    CounselorExamAnalysisSummaryRecord,
    ExamAnalysisSummaryRecord,
    ExamComparisonRecord,
)
from . import errors
from .models import (
    ActorContext,
    CounselorExamAnalysisSummaryView,
    CursorPage,
    ExamAnalysisDetailView,
    ExamAnalysisReadFilter,
    ExamAnalysisReportView,
    ExamAnalysisSummaryView,
    ExamComparisonExamView,
    ExamComparisonPointView,
    ExamComparisonSeriesView,
    ExamComparisonView,
    ExamDateRange,
    StudentExamAnalysisStatus,
    StudentUnreadExamAnalysisStatusView,
    SubjectQuestionDetailView,
    SubjectQuestionView,
    to_exam_analysis_detail_view,
    to_student_exam_analysis_status,
)


def _encode_cursor(exam_date: date, identifier: domain.ExamAnalysisId) -> str:
    raw = f"{exam_date.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(
    value: str | None,
) -> tuple[date, domain.ExamAnalysisId] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        date_text, identifier_text = raw.split("|", maxsplit=1)
        exam_date = date.fromisoformat(date_text)
        identifier = domain.ExamAnalysisId(UUID(identifier_text))
    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid exam analysis pagination cursor") from error
    return exam_date, identifier


def _subject_percentages(
    report_data: Mapping[str, Any],
) -> dict[domain.SubjectId, float]:
    raw_subjects: object = report_data.get("subjects")
    if not isinstance(raw_subjects, list):
        raise errors.ExamAnalysisReportNotFound(
            "completed exam analysis report data is invalid"
        )

    percentages: dict[domain.SubjectId, float] = {}
    for raw_subject in cast(list[object], raw_subjects):
        if not isinstance(raw_subject, dict):
            raise errors.ExamAnalysisReportNotFound(
                "completed exam analysis report data is invalid"
            )
        subject_data: dict[str, object] = cast(dict[str, object], raw_subject)
        raw_subject_id = subject_data.get("subject_id")
        raw_percentage = subject_data.get("percentage")
        if (
            not isinstance(raw_subject_id, str)
            or isinstance(raw_percentage, bool)
            or not isinstance(raw_percentage, int | float)
        ):
            raise errors.ExamAnalysisReportNotFound(
                "completed exam analysis report data is invalid"
            )
        try:
            subject_id = domain.SubjectId(UUID(raw_subject_id))
        except ValueError as error:
            raise errors.ExamAnalysisReportNotFound(
                "completed exam analysis report data is invalid"
            ) from error
        percentages[subject_id] = float(raw_percentage)
    return percentages


class ExamAnalysisQueryService:
    def __init__(
        self,
        *,
        session_maker: async_sessionmaker[AsyncSession],
        repo: ExamAnalysisRepo,
        counselor_lookup: CounselorAssignmentLookup,
        outbox_writer: OutboxWriter,
    ) -> None:
        self._session_maker = session_maker
        self._repo = repo
        self._counselor_lookup = counselor_lookup
        self._outbox_writer = outbox_writer

    async def query_unread_statuses(
        self,
        actor: ActorContext,
        student_ids: tuple[domain.UserId, ...],
    ) -> tuple[StudentUnreadExamAnalysisStatusView, ...]:
        if not (actor.is_counselor or actor.is_platform_admin):
            raise errors.ExamAnalysisAccessDenied(
                "a counselor or administrator account is required"
            )

        raw_student_ids = tuple(UUID(str(student_id)) for student_id in student_ids)
        async with self._session_maker() as session:
            assignments_raw = await self._counselor_lookup.assigned_student_assignments(
                session,
                counselor_id=actor.user_id,
                student_ids=raw_student_ids,
            )
            if frozenset(assignments_raw.keys()) != frozenset(raw_student_ids):
                raise errors.ExamAnalysisAccessDenied(
                    "one or more students are not assigned to this counselor"
                )

            assignments: dict[domain.UserId, datetime] = {
                domain.UserId(sid): at for sid, at in assignments_raw.items()
            }
            unread_student_ids = (
                await self._repo.student_ids_with_unread_completed_analysis(
                    session,
                    assignments=assignments,
                )
            )

        return tuple(
            StudentUnreadExamAnalysisStatusView(
                student_id=student_id,
                has_unread_exam_analysis=student_id in unread_student_ids,
            )
            for student_id in student_ids
        )

    async def list_own_exam_analyses(
        self,
        actor: ActorContext,
        *,
        status: StudentExamAnalysisStatus | None,
        periods: tuple[ExamDateRange, ...] | None,
        cursor: str | None,
        limit: int,
    ) -> CursorPage[ExamAnalysisSummaryView]:
        if not actor.is_student:
            raise errors.ExamAnalysisAccessDenied(
                "only students can list their exam analyses"
            )

        return await self._list_exam_analyses(
            student_id=actor.user_id,
            status=status,
            periods=periods,
            cursor=cursor,
            limit=limit,
        )

    async def list_student_exam_analyses(
        self,
        actor: ActorContext,
        student_id: domain.UserId,
        *,
        read_filter: ExamAnalysisReadFilter | None = ExamAnalysisReadFilter.ALL,
        periods: tuple[ExamDateRange, ...] | None,
        cursor: str | None,
        limit: int,
    ) -> CursorPage[CounselorExamAnalysisSummaryView]:
        if not (actor.is_counselor or actor.is_platform_admin):
            raise errors.ExamAnalysisAccessDenied(
                "a counselor or administrator account is required"
            )

        self._validate_page_request(
            periods=periods,
            limit=limit,
        )
        decoded_cursor = _decode_cursor(cursor)
        async with self._session_maker() as session:
            assigned_at = await self._counselor_lookup.get_assigned_at(
                session,
                counselor_id=actor.user_id,
                student_id=student_id,
            )
            if assigned_at is None:
                raise errors.ExamAnalysisAccessDenied(
                    "counselor is not assigned to this student"
                )

            records = await self._repo.list_counselor_summaries(
                session,
                student_id=student_id,
                assigned_at=assigned_at,
                read_filter=self._domain_read_filter(read_filter),
                exam_date_ranges=self._repo_date_ranges(periods),
                cursor=decoded_cursor,
                limit=limit + 1,
            )

        return self._counselor_summary_page(records, limit)

    async def _list_exam_analyses(
        self,
        *,
        student_id: domain.UserId,
        status: StudentExamAnalysisStatus | None,
        periods: tuple[ExamDateRange, ...] | None,
        cursor: str | None,
        limit: int,
    ) -> CursorPage[ExamAnalysisSummaryView]:
        self._validate_page_request(
            periods=periods,
            limit=limit,
        )
        decoded_cursor = _decode_cursor(cursor)
        async with self._session_maker() as session:
            records = await self._repo.list_summaries(
                session,
                student_id=student_id,
                statuses=self._domain_status_filter(status),
                exam_date_ranges=self._repo_date_ranges(periods),
                cursor=decoded_cursor,
                limit=limit + 1,
            )

        return self._summary_page(records, limit)

    @staticmethod
    def _domain_status_filter(
        status: StudentExamAnalysisStatus | None,
    ) -> tuple[domain.ExamAnalysisStatus, ...] | None:
        if status is None:
            return None
        if status is StudentExamAnalysisStatus.PROCESSING:
            return (
                domain.ExamAnalysisStatus.PROCESSING,
                domain.ExamAnalysisStatus.FAILED,
            )
        return (domain.ExamAnalysisStatus(status.value),)

    @staticmethod
    def _domain_read_filter(
        read_filter: ExamAnalysisReadFilter | None,
    ) -> domain.CounselorExamReadStatus | None:
        if read_filter is None or read_filter is ExamAnalysisReadFilter.ALL:
            return None

        if read_filter is ExamAnalysisReadFilter.READ:
            return domain.CounselorExamReadStatus.READ

        if read_filter is ExamAnalysisReadFilter.UNREAD:
            return domain.CounselorExamReadStatus.UNREAD

        if read_filter is ExamAnalysisReadFilter.UNASSIGNED:
            return domain.CounselorExamReadStatus.UNASSIGNED

        return None

    @staticmethod
    def _validate_page_request(
        *,
        periods: tuple[ExamDateRange, ...] | None,
        limit: int,
    ) -> None:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        if periods is not None and not 1 <= len(periods) <= 12:
            raise ValueError("period count must be between 1 and 12")

    @staticmethod
    def _repo_date_ranges(
        periods: tuple[ExamDateRange, ...] | None,
    ) -> tuple[tuple[date, date], ...] | None:
        if periods is None:
            return None

        return tuple((period.start_date, period.end_date) for period in periods)

    @staticmethod
    def _summary_page(
        records: list[ExamAnalysisSummaryRecord],
        limit: int,
    ) -> CursorPage[ExamAnalysisSummaryView]:
        visible = records[:limit]
        items = tuple(
            ExamAnalysisSummaryView(
                id=record.id,
                title=record.title,
                status=to_student_exam_analysis_status(record.status),
                exam_date=record.exam_date,
            )
            for record in visible
        )
        next_cursor = (
            _encode_cursor(items[-1].exam_date, items[-1].id)
            if len(records) > limit
            else None
        )

        return CursorPage(items=items, next_cursor=next_cursor)

    @staticmethod
    def _counselor_summary_page(
        records: list[CounselorExamAnalysisSummaryRecord],
        limit: int,
    ) -> CursorPage[CounselorExamAnalysisSummaryView]:
        visible = records[:limit]
        items = tuple(
            CounselorExamAnalysisSummaryView(
                id=record.id,
                title=record.title,
                status=to_student_exam_analysis_status(record.status),
                exam_date=record.exam_date,
                read_status=record.read_status,
            )
            for record in visible
        )
        next_cursor = (
            _encode_cursor(items[-1].exam_date, items[-1].id)
            if len(records) > limit
            else None
        )

        return CursorPage(items=items, next_cursor=next_cursor)

    async def get_exam_analysis(
        self,
        actor: ActorContext,
        exam_analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker() as session:
            analysis = await self._repo.get_by_id(session, exam_analysis_id)
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            return to_exam_analysis_detail_view(analysis)

    async def get_subject_question_detail(
        self,
        actor: ActorContext,
        exam_analysis_id: domain.ExamAnalysisId,
        subject_id: domain.SubjectId,
    ) -> SubjectQuestionDetailView:
        async with self._session_maker() as session:
            record = await self._repo.get_subject_detail(
                session,
                exam_analysis_id,
                subject_id,
            )
            if record is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {exam_analysis_id} not found"
                )

            if record.student_id != actor.user_id:
                staff_can_read = (
                    record.status is domain.ExamAnalysisStatus.COMPLETED
                    and (actor.is_counselor or actor.is_platform_admin)
                    and await self._counselor_lookup.is_assigned(
                        session,
                        counselor_id=actor.user_id,
                        student_id=record.student_id,
                    )
                )
                if not staff_can_read:
                    raise errors.ExamAnalysisAccessDenied(
                        "access denied to exam subject detail"
                    )

            if record.subject is None:
                raise errors.SubjectResultNotFound(
                    f"subject {subject_id} was not found in exam analysis "
                    f"{exam_analysis_id}"
                )

            subject = record.subject
            questions = tuple(
                SubjectQuestionView(
                    id=question.id,
                    question_number=question.question_number,
                    topic_id=question.topic_id,
                    response_status=question.response_status,
                    reason=question.reason,
                    solution_understanding=question.solution_understanding,
                    created_at=question.created_at,
                )
                for question in sorted(
                    subject.questions.values(),
                    key=lambda item: item.question_number,
                )
            )
            return SubjectQuestionDetailView(
                total_questions=subject.total_questions,
                correct=subject.correct,
                wrong=subject.wrong,
                unanswered=subject.unanswered,
                uncertain_correct=subject.uncertain_correct,
                created_at=subject.created_at,
                questions=questions,
            )

    async def get_completed_exam_report(
        self,
        actor: ActorContext,
        exam_analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportView:
        async with self._session_maker.begin() as session:
            projection = await self._repo.get_report_projection(
                session, exam_analysis_id
            )
            if projection is None:
                # Distinguish between non-existent analysis and incomplete analysis
                if not await self._repo.exists_by_id(session, exam_analysis_id):
                    raise errors.ExamAnalysisNotFound(
                        f"exam analysis {exam_analysis_id} not found"
                    )
                raise errors.ExamAnalysisReportNotFound(
                    f"completed report for exam analysis {exam_analysis_id} not found"
                )

            mark_counselor_read = False
            if projection.student_id != actor.user_id:
                is_assigned = (
                    actor.is_counselor or actor.is_platform_admin
                ) and await self._counselor_lookup.is_assigned(
                    session,
                    counselor_id=actor.user_id,
                    student_id=projection.student_id,
                )
                if not is_assigned:
                    raise errors.ExamAnalysisAccessDenied(
                        "access denied to exam analysis report"
                    )
                mark_counselor_read = True

            if mark_counselor_read:
                analysis = await self._repo.get_for_counselor_read(
                    session, projection.exam_analysis_id
                )
                if analysis is None:
                    raise errors.ExamAnalysisNotFound(
                        f"exam analysis {exam_analysis_id} not found"
                    )
                if analysis.mark_read_by_counselor(at=datetime.now(UTC)):
                    persisted = await self._repo.mark_counselor_read(session, analysis)
                    if persisted:
                        await self._outbox_writer.write(
                            session=session,
                            events=analysis.collect_events(),
                            schema_version=1,
                        )

            return ExamAnalysisReportView(
                exam_analysis_id=projection.exam_analysis_id,
                student_id=projection.student_id,
                exam_date=projection.exam_date,
                report_data=projection.report_data,
                created_at=projection.created_at,
                updated_at=projection.updated_at,
            )

    async def compare_exam_analyses(
        self,
        actor: ActorContext,
        *,
        exam_analysis_ids: tuple[domain.ExamAnalysisId, ...],
        subject_ids: tuple[domain.SubjectId, ...],
    ) -> ExamComparisonView:
        async with self._session_maker() as session:
            records = await self._repo.get_comparison_records(
                session, exam_analysis_ids
            )
            if len(records) != len(exam_analysis_ids):
                raise errors.ExamAnalysisNotFound(
                    "one or more exam analyses were not found"
                )

            percentages_by_exam: dict[
                domain.ExamAnalysisId, dict[domain.SubjectId, float]
            ] = {}
            candidates: list[domain.ExamComparisonCandidate] = []
            for record in records:
                if (
                    record.status is domain.ExamAnalysisStatus.COMPLETED
                    and record.report_data is None
                ):
                    raise errors.ExamAnalysisReportNotFound(
                        "one or more completed exam analysis reports were not found"
                    )
                percentages = (
                    _subject_percentages(record.report_data)
                    if record.report_data is not None
                    else {}
                )
                percentages_by_exam[record.id] = percentages
                candidates.append(
                    domain.ExamComparisonCandidate(
                        exam_analysis_id=record.id,
                        student_id=record.student_id,
                        status=record.status,
                        subject_ids=frozenset(percentages),
                    )
                )

            domain.validate_exam_comparison(tuple(candidates), subject_ids)
            student_id = candidates[0].student_id
            await self._authorize_comparison(session, actor, student_id)

        ordered_records = sorted(
            records, key=lambda record: (record.exam_date, record.id)
        )
        return self._comparison_view(
            student_id=student_id,
            records=ordered_records,
            subject_ids=subject_ids,
            percentages_by_exam=percentages_by_exam,
        )

    async def _authorize_comparison(
        self,
        session: AsyncSession,
        actor: ActorContext,
        student_id: domain.UserId,
    ) -> None:
        if actor.is_student:
            if actor.user_id != student_id:
                raise errors.ExamAnalysisAccessDenied(
                    "students can compare only their own exam analyses"
                )
            return
        if actor.is_counselor or actor.is_platform_admin:
            if not await self._counselor_lookup.is_assigned(
                session,
                counselor_id=actor.user_id,
                student_id=student_id,
            ):
                raise errors.ExamAnalysisAccessDenied(
                    "counselor is not assigned to this student"
                )
            return
        raise errors.ExamAnalysisAccessDenied(
            "a student, counselor, or administrator account is required"
        )

    @staticmethod
    def _comparison_view(
        *,
        student_id: domain.UserId,
        records: list[ExamComparisonRecord],
        subject_ids: tuple[domain.SubjectId, ...],
        percentages_by_exam: dict[domain.ExamAnalysisId, dict[domain.SubjectId, float]],
    ) -> ExamComparisonView:
        exams = tuple(
            ExamComparisonExamView(
                exam_analysis_id=record.id,
                title=record.title,
                exam_date=record.exam_date,
            )
            for record in records
        )
        series = tuple(
            ExamComparisonSeriesView(
                subject_id=subject_id,
                points=tuple(
                    ExamComparisonPointView(
                        exam_analysis_id=record.id,
                        percentage=percentages_by_exam[record.id][subject_id],
                    )
                    for record in records
                ),
            )
            for subject_id in subject_ids
        )
        return ExamComparisonView(
            student_id=student_id,
            exams=exams,
            series=series,
        )

    async def get_completed_analysis(
        self,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisDetailView | None:
        async with self._session_maker() as session:
            analysis = await self._repo.get_by_id(session, analysis_id)
            if analysis is None:
                return None

            return to_exam_analysis_detail_view(analysis)

    async def get_report(
        self,
        analysis_id: domain.ExamAnalysisId,
    ) -> ExamAnalysisReportView | None:
        async with self._session_maker() as session:
            projection = await self._repo.get_report_projection(session, analysis_id)
            if projection is None:
                return None

            return ExamAnalysisReportView(
                exam_analysis_id=projection.exam_analysis_id,
                student_id=projection.student_id,
                exam_date=projection.exam_date,
                report_data=projection.report_data,
                created_at=projection.created_at,
                updated_at=projection.updated_at,
            )
