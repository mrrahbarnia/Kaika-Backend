from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .... import application, domain


class CreateExamAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=255)
    exam_date: date


class UpdateExamAnalysisDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=255)
    exam_date: date | None = None
    version: int = Field(gt=0)


class CreatePeriodWindowIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date
    end_date: date
    max_exams: int = Field(gt=0)


class UpsertSubjectResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_questions: int = Field(gt=0)
    correct: int = Field(ge=0)
    wrong: int = Field(ge=0)
    unanswered: int = Field(ge=0)
    uncertain_correct: int = Field(ge=0)
    version: int = Field(gt=0)


class QuestionAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_number: int = Field(gt=0)
    topic_id: domain.TopicId
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding


class UpsertQuestionAnalysesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(gt=0)
    questions: list[QuestionAnalysisIn]


class CompleteExamAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int | None = Field(default=None, gt=0)


class CompareExamAnalysesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exam_analysis_ids: Annotated[
        list[domain.ExamAnalysisId],
        Field(min_length=2, max_length=5),
    ]
    subject_ids: Annotated[list[domain.SubjectId], Field(min_length=2)]

    @field_validator("exam_analysis_ids")
    @classmethod
    def validate_distinct_exam_analysis_ids(
        cls,
        value: list[domain.ExamAnalysisId],
    ) -> list[domain.ExamAnalysisId]:
        if len(set(value)) != len(value):
            raise ValueError("exam_analysis_ids must contain distinct values")

        return value

    @field_validator("subject_ids")
    @classmethod
    def validate_distinct_subject_ids(
        cls,
        value: list[domain.SubjectId],
    ) -> list[domain.SubjectId]:
        if len(set(value)) != len(value):
            raise ValueError("subject_ids must contain distinct values")

        return value


# ============================== Output DTOs ==============================


class QuestionAnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.QuestionAnalysisId
    question_number: int
    topic_id: domain.TopicId
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding
    created_at: datetime
    updated_at: datetime


class SubjectResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.SubjectResultId
    subject_id: domain.SubjectId
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    created_at: datetime
    updated_at: datetime
    questions: list[QuestionAnalysisOut]


class SubjectQuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.QuestionAnalysisId
    question_number: int
    topic_id: domain.TopicId
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding
    created_at: datetime


class SubjectQuestionDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    created_at: datetime
    questions: tuple[SubjectQuestionOut, ...]


class ExamAnalysisDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ExamAnalysisId
    title: str
    exam_date: date
    status: application.StudentExamAnalysisStatus
    version: int
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    subjects: list[SubjectResultOut]


class ExamAnalysisSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ExamAnalysisId
    title: str
    status: application.StudentExamAnalysisStatus
    exam_date: date


class ExamAnalysisSummaryPageOut(BaseModel):
    items: tuple[ExamAnalysisSummaryOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description=(
                "Opaque cursor for the next page; null on the last page. Reuse "
                "the same filters when requesting the next page."
            )
        ),
    ]


class CounselorExamAnalysisSummaryOut(ExamAnalysisSummaryOut):
    read_status: domain.CounselorExamReadStatus


class CounselorExamAnalysisSummaryPageOut(BaseModel):
    items: tuple[CounselorExamAnalysisSummaryOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(
            description=(
                "Opaque cursor for the next page; null on the last page. Reuse "
                "the same filters when requesting the next page."
            )
        ),
    ]


class StudentUnreadExamAnalysisStatusQueryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_ids: Annotated[
        list[domain.UserId],
        Field(min_length=1, max_length=100),
    ]

    @field_validator("student_ids")
    @classmethod
    def validate_unique_student_ids(
        cls, student_ids: list[domain.UserId]
    ) -> list[domain.UserId]:
        if len(student_ids) != len(set(student_ids)):
            raise ValueError("student_ids must be unique")
        return student_ids


class StudentUnreadExamAnalysisStatusOut(BaseModel):
    student_id: domain.UserId
    has_unread_exam_analysis: bool


class StudentUnreadExamAnalysisStatusQueryOut(BaseModel):
    items: tuple[StudentUnreadExamAnalysisStatusOut, ...]


class ExamAnalysisReportSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_count: int
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    questions_requiring_analysis: int


class ExamAnalysisSubjectReportOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: domain.SubjectId
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    percentage: float
    questions_requiring_analysis: int
    reason_distribution: dict[domain.QuestionReason, int]
    category_distribution: dict[domain.ReasonCategory, int]
    topic_distribution: dict[domain.TopicId, int]
    most_frequent_reason: domain.QuestionReason | None
    most_frequent_topic_id: domain.TopicId | None


class ExamAnalysisReportDataOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    summary: ExamAnalysisReportSummaryOut
    subjects: tuple[ExamAnalysisSubjectReportOut, ...]
    reason_distribution: dict[domain.QuestionReason, int]
    category_distribution: dict[domain.ReasonCategory, int]
    topic_distribution: dict[domain.TopicId, int]


class ExamAnalysisReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exam_analysis_id: domain.ExamAnalysisId
    student_id: domain.UserId
    exam_date: date
    report_data: ExamAnalysisReportDataOut
    created_at: datetime
    updated_at: datetime


class ExamComparisonExamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exam_analysis_id: domain.ExamAnalysisId
    title: str
    exam_date: date


class ExamComparisonPointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exam_analysis_id: domain.ExamAnalysisId
    percentage: float


class ExamComparisonSeriesOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    subject_id: domain.SubjectId
    points: tuple[ExamComparisonPointOut, ...]


class ExamComparisonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    student_id: domain.UserId
    exams: tuple[ExamComparisonExamOut, ...]
    series: tuple[ExamComparisonSeriesOut, ...]


class PeriodWindowOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.PeriodWindowId
    start_date: date
    end_date: date
    max_exams: int
    created_at: datetime
    updated_at: datetime


class PeriodWindowPageOut(BaseModel):
    items: tuple[PeriodWindowOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(description="Opaque cursor for the next page; null on the last page."),
    ]
