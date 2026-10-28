from datetime import date, datetime

from src.shared.const import AggregateRoot

from . import errors, events, types


def _serialize_structured_payload(
    payload: types.StructuredReportPayload,
) -> types.StructuredReportDict:
    sections_list: list[types.ReportSectionDict] = []
    for s in payload.sections:
        chart_dict: types.ChartPayloadDict = {
            "chart_type": s.evidence.chart.chart_type.value,
            "student_value": s.evidence.chart.student_value,
            "recommended_value": s.evidence.chart.recommended_value,
            "unit": s.evidence.chart.unit,
            "labels": list(s.evidence.chart.labels),
            "data_points": list(s.evidence.chart.data_points),
        }
        evidence_dict: types.EvidenceCardDict = {
            "chart": chart_dict,
            "metrics": s.evidence.metrics,
            "historical_comparison": s.evidence.historical_comparison,
        }
        recommendation_dict: types.RecommendationCardDict = {
            "prescription_type": (
                s.recommendation.prescription_type.value
                if s.recommendation.prescription_type
                else None
            ),
            "confidence_level": s.recommendation.confidence_level.value,
            "repetition_count": s.recommendation.repetition_count,
            "action_text": s.recommendation.action_text,
            "target_block_count": s.recommendation.target_block_count,
        }
        section_dict: types.ReportSectionDict = {
            "section_id": s.section_id,
            "category": s.category.value,
            "pattern_type": s.pattern_type.value,
            "catalog_id": str(s.catalog_id),
            "headline": s.headline,
            "narrative": s.narrative,
            "evidence": evidence_dict,
            "recommendation": recommendation_dict,
        }
        sections_list.append(section_dict)

    summary_dict: types.ReportSummaryDict = {
        "total_superpowers": payload.summary.total_superpowers,
        "total_bottlenecks": payload.summary.total_bottlenecks,
        "has_habit_telemetry": payload.summary.has_habit_telemetry,
    }

    result: types.StructuredReportDict = {
        "general_narrative": payload.general_narrative,
        "summary": summary_dict,
        "sections": sections_list,
    }
    return result


def _empty_structured_report(
    *, has_habit_telemetry: bool = False
) -> types.StructuredReportDict:
    summary_dict: types.ReportSummaryDict = {
        "total_superpowers": 0,
        "total_bottlenecks": 0,
        "has_habit_telemetry": has_habit_telemetry,
    }
    result: types.StructuredReportDict = {
        "general_narrative": "",
        "summary": summary_dict,
        "sections": [],
    }
    return result


class InsightReport(AggregateRoot):
    id: types.InsightReportId
    student_id: types.UserId
    period_start_date: date
    period_end_date: date
    exam_analysis_ids: tuple[types.ExamAnalysisId, ...]
    status: types.InsightReportStatus
    evidence_payload: types.StructuredReportDict
    narrative_text: str | None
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
        student_id: types.UserId,
        period_start_date: date,
        period_end_date: date,
        exam_analysis_ids: tuple[types.ExamAnalysisId, ...],
        status: types.InsightReportStatus,
        evidence_payload: types.StructuredReportDict,
        narrative_text: str | None,
        has_habit_telemetry: bool,
        created_at: datetime,
        updated_at: datetime,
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
        self.student_id = student_id
        self.period_start_date = period_start_date
        self.period_end_date = period_end_date
        self.exam_analysis_ids = exam_analysis_ids
        self.status = status
        self.evidence_payload = evidence_payload
        self.narrative_text = narrative_text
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
        student_id: types.UserId,
        period_start_date: date,
        period_end_date: date,
        exam_analysis_ids: tuple[types.ExamAnalysisId, ...],
        has_habit_telemetry: bool,
        evidence_payload: types.StructuredReportDict | None = None,
        at: datetime,
    ) -> "InsightReport":
        return cls(
            id=id,
            student_id=student_id,
            period_start_date=period_start_date,
            period_end_date=period_end_date,
            exam_analysis_ids=exam_analysis_ids,
            status=types.InsightReportStatus.GENERATING,
            evidence_payload=(
                evidence_payload
                if evidence_payload is not None
                else _empty_structured_report(has_habit_telemetry=has_habit_telemetry)
            ),
            narrative_text=None,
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

        self.evidence_payload = _serialize_structured_payload(payload)
        self.narrative_text = payload.general_narrative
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

    def mark_counselor_read(self, at: datetime) -> None:
        if self.counselor_read_at is None:
            self.counselor_read_at = at
            self.updated_at = at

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
