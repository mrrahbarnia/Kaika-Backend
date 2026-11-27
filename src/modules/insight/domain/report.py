from datetime import date, datetime

from src.shared.const import AggregateRoot

from . import errors, events, types


class InsightReport(AggregateRoot):
    id: types.InsightReportId
    generation_run_id: types.GenerationRunId
    student_id: types.UserId
    period_start_date: date
    period_end_date: date
    exam_analysis_ids: tuple[types.ExamAnalysisId, ...]
    status: types.InsightReportStatus
    general_narrative: str
    summary: types.ReportSummaryPayload
    sections: tuple[types.InsightReportSection, ...]
    courses: tuple[types.InsightCourseGroup, ...]
    has_habit_telemetry: bool
    reviewed_by_user_id: types.UserId | None
    counselor_reviewed_at: datetime | None
    counselor_read_at: datetime | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime

    def __init__(
        self,
        *,
        id: types.InsightReportId,
        generation_run_id: types.GenerationRunId,
        student_id: types.UserId,
        period_start_date: date,
        period_end_date: date,
        exam_analysis_ids: tuple[types.ExamAnalysisId, ...],
        status: types.InsightReportStatus,
        general_narrative: str,
        summary: types.ReportSummaryPayload,
        sections: tuple[types.InsightReportSection, ...],
        has_habit_telemetry: bool,
        created_at: datetime,
        updated_at: datetime,
        courses: tuple[types.InsightCourseGroup, ...] = (),
        reviewed_by_user_id: types.UserId | None = None,
        counselor_reviewed_at: datetime | None = None,
        counselor_read_at: datetime | None = None,
        published_at: datetime | None = None,
    ) -> None:
        super().__init__()
        if period_start_date > period_end_date:
            raise errors.InvalidPeriodWindowError()

        if len(exam_analysis_ids) == 0:
            raise errors.EmptyExamAnalysisListError()

        self.id = id
        self.generation_run_id = generation_run_id
        self.student_id = student_id
        self.period_start_date = period_start_date
        self.period_end_date = period_end_date
        self.exam_analysis_ids = exam_analysis_ids
        self.status = status
        self.general_narrative = general_narrative
        self.summary = summary
        self.sections = sections
        self.courses = courses
        self.has_habit_telemetry = has_habit_telemetry
        self.reviewed_by_user_id = reviewed_by_user_id
        self.counselor_reviewed_at = counselor_reviewed_at
        self.counselor_read_at = counselor_read_at
        self.published_at = published_at
        self.created_at = created_at
        self.updated_at = updated_at

    @classmethod
    def create(
        cls,
        *,
        id: types.InsightReportId,
        generation_run_id: types.GenerationRunId,
        student_id: types.UserId,
        period_start_date: date,
        period_end_date: date,
        exam_analysis_ids: tuple[types.ExamAnalysisId, ...],
        has_habit_telemetry: bool,
        general_narrative: str = "",
        summary: types.ReportSummaryPayload | None = None,
        sections: tuple[types.InsightReportSection, ...] = (),
        courses: tuple[types.InsightCourseGroup, ...] = (),
        at: datetime,
    ) -> "InsightReport":
        return cls(
            id=id,
            generation_run_id=generation_run_id,
            student_id=student_id,
            period_start_date=period_start_date,
            period_end_date=period_end_date,
            exam_analysis_ids=exam_analysis_ids,
            status=types.InsightReportStatus.GENERATING,
            general_narrative=general_narrative,
            summary=(
                summary
                if summary is not None
                else types.ReportSummaryPayload(
                    total_superpowers=0,
                    total_bottlenecks=0,
                    has_habit_telemetry=has_habit_telemetry,
                )
            ),
            sections=sections,
            courses=courses,
            has_habit_telemetry=has_habit_telemetry,
            created_at=at,
            updated_at=at,
        )

    def _check_mutable(self) -> None:
        if self.status in (
            types.InsightReportStatus.PUBLISHED,
            types.InsightReportStatus.EXPIRED_AUTO_PUBLISHED,
            types.InsightReportStatus.REJECTED,
        ):
            raise errors.ReportImmutableError()

    def begin_synthesizing(self, at: datetime) -> None:
        self._check_mutable()
        if self.status is types.InsightReportStatus.SYNTHESIZING:
            self.updated_at = at
            return

        if self.status is not types.InsightReportStatus.GENERATING:
            raise errors.InvalidReportStatusTransitionError()

        self.status = types.InsightReportStatus.SYNTHESIZING
        self.updated_at = at

    def attach_narrative(
        self,
        *,
        payload: types.StructuredReportPayload,
        has_assigned_counselor: bool,
        at: datetime,
    ) -> None:
        self._check_mutable()
        if self.status not in (
            types.InsightReportStatus.GENERATING,
            types.InsightReportStatus.SYNTHESIZING,
        ):
            raise errors.InvalidReportStatusTransitionError()

        self.general_narrative = payload.general_narrative
        self.summary = payload.summary
        self.sections = payload.sections
        self.courses = payload.courses
        self.updated_at = at

        if has_assigned_counselor:
            self.status = types.InsightReportStatus.PENDING_COUNSELOR_REVIEW
            self._record(
                events.InsightReportAwaitingCounselor(
                    report_id=self.id,
                    student_id=self.student_id,
                    period_start_date=self.period_start_date,
                    period_end_date=self.period_end_date,
                    occurred_at=at,
                )
            )
        else:
            self.status = types.InsightReportStatus.PUBLISHED
            self.published_at = at
            self._record(
                events.InsightReportPublished(
                    report_id=self.id,
                    student_id=self.student_id,
                    period_start_date=self.period_start_date,
                    period_end_date=self.period_end_date,
                    is_auto_released=False,
                    occurred_at=at,
                )
            )

    def approve(self, *, counselor_id: types.UserId, at: datetime) -> None:
        self._check_mutable()
        if self.status is not types.InsightReportStatus.PENDING_COUNSELOR_REVIEW:
            raise errors.InvalidReportStatusTransitionError()

        self.status = types.InsightReportStatus.PUBLISHED
        self.reviewed_by_user_id = counselor_id
        self.counselor_reviewed_at = at
        self.published_at = at
        self.updated_at = at

        self._record(
            events.InsightReportPublished(
                report_id=self.id,
                student_id=self.student_id,
                period_start_date=self.period_start_date,
                period_end_date=self.period_end_date,
                is_auto_released=False,
                occurred_at=at,
            )
        )

    def reject(self, *, counselor_id: types.UserId, at: datetime) -> None:
        self._check_mutable()
        if self.status is not types.InsightReportStatus.PENDING_COUNSELOR_REVIEW:
            raise errors.InvalidReportStatusTransitionError()

        self.status = types.InsightReportStatus.REJECTED
        self.reviewed_by_user_id = counselor_id
        self.counselor_reviewed_at = at
        self.updated_at = at

    def auto_release_sla(self, at: datetime) -> None:
        self._check_mutable()
        if self.status is not types.InsightReportStatus.PENDING_COUNSELOR_REVIEW:
            raise errors.InvalidReportStatusTransitionError()

        self.status = types.InsightReportStatus.EXPIRED_AUTO_PUBLISHED
        self.published_at = at
        self.updated_at = at

        self._record(
            events.InsightReportPublished(
                report_id=self.id,
                student_id=self.student_id,
                period_start_date=self.period_start_date,
                period_end_date=self.period_end_date,
                is_auto_released=True,
                occurred_at=at,
            )
        )
