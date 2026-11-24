from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .... import application, domain

# ============================== Input DTOs ==============================


class CreateExamSeasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Annotated[
        domain.ExamSeasonKind,
        Field(description="Exam season kind: academic_year or summer."),
    ]
    jalali_year: Annotated[
        int,
        Field(
            ge=1400,
            le=1500,
            description=(
                "Jalali year for the season (e.g. 1405 for 'سال تحصیلی ۱۴۰۵-۱۴۰۶' "
                "or 1406 for 'تابستان ۱۴۰۶')."
            ),
        ),
    ]
    is_active: Annotated[
        bool,
        Field(
            default=False,
            description=(
                "When true, activates this season immediately and deactivates any "
                "previously active season."
            ),
        ),
    ] = False


class ScheduledExamSubjectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_id: Annotated[
        domain.SubjectId,
        Field(description="Learning Directory SUBJECT ID."),
    ]
    total_questions: int = Field(gt=0)
    display_order: int = Field(ge=0)
    section_ids: Annotated[list[domain.SectionId], Field(min_length=1)]

    @field_validator("section_ids")
    @classmethod
    def validate_unique_section_ids(
        cls,
        value: list[domain.SectionId],
    ) -> list[domain.SectionId]:
        if len(set(value)) != len(value):
            raise ValueError("section_ids must contain distinct values")

        return value


class CreateScheduledExamIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: domain.ExamProvider
    curriculum_id: domain.CurriculumId
    exam_season_id: domain.ExamSeasonId
    exam_date: date
    subjects: Annotated[list[ScheduledExamSubjectIn], Field(min_length=1)]

    @field_validator("subjects")
    @classmethod
    def validate_unique_subjects(
        cls,
        value: list[ScheduledExamSubjectIn],
    ) -> list[ScheduledExamSubjectIn]:
        subject_ids = [item.subject_id for item in value]
        if len(set(subject_ids)) != len(subject_ids):
            raise ValueError("subjects must contain distinct subject_id values")
        orders = [item.display_order for item in value]
        if len(set(orders)) != len(orders):
            raise ValueError("subjects must contain distinct display_order values")
        return value


class UpdateScheduledExamIn(CreateScheduledExamIn):
    pass


class CreateExamAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheduled_exam_id: domain.ScheduledExamId


class UpsertSubjectResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correct: int = Field(ge=0)
    wrong: int = Field(ge=0)
    unanswered: int = Field(ge=0)
    uncertain_correct: int = Field(ge=0)
    version: int = Field(gt=0)


class QuestionAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_number: int = Field(gt=0)
    section_id: domain.SectionId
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


class ExamSeasonOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ExamSeasonId
    kind: domain.ExamSeasonKind
    jalali_year: int
    title: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ExamSeasonListOut(BaseModel):
    items: tuple[ExamSeasonOut, ...]


class AvailableScheduledExamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ScheduledExamId
    provider: domain.ExamProvider
    exam_season_id: domain.ExamSeasonId
    exam_season_title: str
    exam_date: date
    title: str


class AvailableScheduledExamListOut(BaseModel):
    items: tuple[AvailableScheduledExamOut, ...]


class ScheduledExamSubjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ScheduledExamSubjectId
    subject_id: domain.SubjectId
    total_questions: int
    display_order: int
    section_ids: tuple[domain.SectionId, ...]


class ScheduledExamDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ScheduledExamId
    provider: domain.ExamProvider
    curriculum_id: domain.CurriculumId
    exam_season_id: domain.ExamSeasonId
    exam_season_title: str
    exam_date: date
    title: str
    subjects: tuple[ScheduledExamSubjectOut, ...]
    created_at: datetime
    updated_at: datetime


class ScheduledExamSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.ScheduledExamId
    provider: domain.ExamProvider
    curriculum_id: domain.CurriculumId
    exam_season_id: domain.ExamSeasonId
    exam_season_title: str
    exam_date: date
    title: str
    created_at: datetime
    updated_at: datetime


class ScheduledExamPageOut(BaseModel):
    items: tuple[ScheduledExamSummaryOut, ...]
    next_cursor: Annotated[
        str | None,
        Field(description="Opaque cursor for the next page; null on the last page."),
    ]


class QuestionAnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: domain.QuestionAnalysisId
    question_number: int
    section_id: domain.SectionId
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
    section_id: domain.SectionId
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
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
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
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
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
    section_distribution: dict[domain.SectionId, int]
    most_frequent_reason: domain.QuestionReason | None
    most_frequent_section_id: domain.SectionId | None


class ExamAnalysisReportDataOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: domain.ExamProvider
    title: str
    summary: ExamAnalysisReportSummaryOut
    subjects: tuple[ExamAnalysisSubjectReportOut, ...]
    reason_distribution: dict[domain.QuestionReason, int]
    category_distribution: dict[domain.ReasonCategory, int]
    section_distribution: dict[domain.SectionId, int]


class ExamAnalysisReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exam_analysis_id: domain.ExamAnalysisId
    student_id: domain.UserId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
    exam_date: date
    report_data: ExamAnalysisReportDataOut
    created_at: datetime
    updated_at: datetime


class ExamComparisonExamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exam_analysis_id: domain.ExamAnalysisId
    scheduled_exam_id: domain.ScheduledExamId
    provider: domain.ExamProvider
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
