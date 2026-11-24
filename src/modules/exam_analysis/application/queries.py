import base64
import binascii
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.identity.application import StudentCurriculumLookup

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
    AvailableScheduledExamView,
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
    ExamSeasonView,
    ScheduledExamDetailView,
    ScheduledExamSummaryView,
    StudentExamAnalysisStatus,
    StudentUnreadExamAnalysisStatusView,
    SubjectQuestionDetailView,
    SubjectQuestionView,
    to_exam_analysis_detail_view,
    to_exam_season_view,
    to_scheduled_exam_detail_view,
    to_student_exam_analysis_status,
)


def _encode_analysis_cursor(exam_date: date, identifier: domain.ExamAnalysisId) -> str:
    raw = f"{exam_date.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_analysis_cursor(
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


def _encode_scheduled_exam_cursor(
    exam_date: date, identifier: domain.ScheduledExamId
) -> str:
    raw = f"{exam_date.isoformat()}|{identifier}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_scheduled_exam_cursor(
    value: str | None,
) -> tuple[date, domain.ScheduledExamId] | None:
    if value is None:
        return None
    try:
        raw = base64.urlsafe_b64decode(value.encode()).decode()
        date_text, identifier_text = raw.split("|", maxsplit=1)
        exam_date = date.fromisoformat(date_text)
        identifier = domain.ScheduledExamId(UUID(identifier_text))
    except (binascii.Error, ValueError, UnicodeDecodeError) as error:
        raise ValueError("invalid scheduled exam pagination cursor") from error
    return exam_date, identifier


def _subject_percentages(
    report_data: domain.ExamReportDataDict,
) -> dict[domain.SubjectId, float]:
    percentages: dict[domain.SubjectId, float] = {}
    for subject in report_data["subjects"]:
        try:
            subject_id = domain.SubjectId(UUID(subject["subject_id"]))
        except (KeyError, TypeError, ValueError) as error:
            raise errors.ExamAnalysisReportNotFound(
                "completed exam analysis report data is invalid"
            ) from error

        percentages[subject_id] = float(subject["percentage"])

    return percentages


class ExamAnalysisQueryService:
    def __init__(
        self,
        *,
        session_maker: async_sessionmaker[AsyncSession],
        repo: ExamAnalysisRepo,
        counselor_lookup: CounselorAssignmentLookup,
        student_curriculum_lookup: StudentCurriculumLookup,
        outbox_writer: OutboxWriter,
    ) -> None:
        self._session_maker = session_maker
        self._repo = repo
        self._counselor_lookup = counselor_lookup
        self._student_curriculum_lookup = student_curriculum_lookup
        self._outbox_writer = outbox_writer

    # ============================== Exam Season Reads ==============================

    async def list_exam_seasons(
        self,
        actor: ActorContext,
    ) -> tuple[ExamSeasonView, ...]:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        async with self._session_maker() as session:
            seasons = await self._repo.list_exam_seasons(session)

        return tuple(to_exam_season_view(season) for season in seasons)

    # ============================== Scheduled Exam Reads ==============================

    async def list_available_scheduled_exams(
        self,
        actor: ActorContext,
        *,
        provider: domain.ExamProvider,
    ) -> tuple[AvailableScheduledExamView, ...]:
        if not actor.is_student:
            raise errors.ExamAnalysisAccessDenied(
                "only students can list available scheduled exams"
            )

        today = domain.tehran_today(datetime.now(UTC))

        async with self._session_maker() as session:
            curriculum_id = (
                await self._student_curriculum_lookup.get_active_student_curriculum_id(
                    session, actor.user_id
                )
            )
            if curriculum_id is None:
                raise errors.ExamAnalysisCatalogItemNotFound(
                    "student has no active curriculum"
                )

            records = await self._repo.list_available_scheduled_exams(
                session,
                student_id=actor.user_id,
                curriculum_id=domain.CurriculumId(curriculum_id),
                provider=provider,
                today=today,
            )

        return tuple(
            AvailableScheduledExamView(
                id=record.id,
                provider=record.provider,
                exam_season_id=record.exam_season_id,
                exam_season_title=domain.format_exam_season_title(
                    record.season_kind, record.season_jalali_year
                ),
                exam_date=record.exam_date,
                title=domain.format_exam_title(record.provider, record.exam_date),
            )
            for record in records
        )

    async def get_scheduled_exam(
        self,
        actor: ActorContext,
        scheduled_exam_id: domain.ScheduledExamId,
    ) -> ScheduledExamDetailView:
        async with self._session_maker() as session:
            record = await self._repo.get_scheduled_exam_with_season(
                session, scheduled_exam_id
            )
            if record is None:
                raise errors.ScheduledExamNotFound(
                    f"scheduled exam {scheduled_exam_id} not found"
                )

            scheduled_exam = record.scheduled_exam
            if actor.is_student and not (actor.is_platform_admin or actor.is_counselor):
                curriculum_id = await self._student_curriculum_lookup.get_active_student_curriculum_id(
                    session, actor.user_id
                )
                same_curriculum = curriculum_id is not None and (
                    scheduled_exam.curriculum_id == domain.CurriculumId(curriculum_id)
                )
                if not same_curriculum:
                    has_existing = (
                        await self._repo.student_has_analysis_for_scheduled_exam(
                            session, actor.user_id, scheduled_exam.id
                        )
                    )
                    if not has_existing:
                        raise errors.ExamAnalysisAccessDenied(
                            "access denied to scheduled exam"
                        )

        return to_scheduled_exam_detail_view(scheduled_exam, record.season)

    async def list_scheduled_exams(
        self,
        actor: ActorContext,
        *,
        provider: domain.ExamProvider | None = None,
        curriculum_id: domain.CurriculumId | None = None,
        exam_season_id: domain.ExamSeasonId | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> CursorPage[ScheduledExamSummaryView]:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")

        decoded_cursor = _decode_scheduled_exam_cursor(cursor)

        async with self._session_maker() as session:
            records = await self._repo.list_scheduled_exams(
                session,
                provider=provider,
                curriculum_id=curriculum_id,
                exam_season_id=exam_season_id,
                cursor=decoded_cursor,
                limit=limit + 1,
            )

        visible = records[:limit]
        items = tuple(
            ScheduledExamSummaryView(
                id=record.id,
                provider=record.provider,
                curriculum_id=record.curriculum_id,
                exam_season_id=record.exam_season_id,
                exam_season_title=domain.format_exam_season_title(
                    record.season_kind, record.season_jalali_year
                ),
                exam_date=record.exam_date,
                title=domain.format_exam_title(record.provider, record.exam_date),
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
            for record in visible
        )
        next_cursor = (
            _encode_scheduled_exam_cursor(items[-1].exam_date, items[-1].id)
            if len(records) > limit
            else None
        )
        return CursorPage(items=items, next_cursor=next_cursor)

    # ============================== Exam Analysis Reads ==============================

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
        decoded_cursor = _decode_analysis_cursor(cursor)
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
        decoded_cursor = _decode_analysis_cursor(cursor)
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
                scheduled_exam_id=record.scheduled_exam_id,
                provider=record.provider,
                title=domain.format_exam_title(record.provider, record.exam_date),
                status=to_student_exam_analysis_status(record.status),
                exam_date=record.exam_date,
            )
            for record in visible
        )
        next_cursor = (
            _encode_analysis_cursor(items[-1].exam_date, items[-1].id)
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
                scheduled_exam_id=record.scheduled_exam_id,
                provider=record.provider,
                title=domain.format_exam_title(record.provider, record.exam_date),
                status=to_student_exam_analysis_status(record.status),
                exam_date=record.exam_date,
                read_status=record.read_status,
            )
            for record in visible
        )
        next_cursor = (
            _encode_analysis_cursor(items[-1].exam_date, items[-1].id)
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
                    section_id=question.section_id,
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
                scheduled_exam_id=projection.scheduled_exam_id,
                provider=projection.provider,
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
                scheduled_exam_id=record.scheduled_exam_id,
                provider=record.provider,
                title=domain.format_exam_title(record.provider, record.exam_date),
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
