from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .... import domain


class CreateExamAnalysisIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=255)
    exam_date: date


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
    topic_id: UUID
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


# ============================== Output DTOs ==============================


class QuestionAnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question_number: int
    topic_id: UUID
    response_status: domain.ResponseStatus
    reason: domain.QuestionReason
    solution_understanding: domain.SolutionUnderstanding
    created_at: datetime
    updated_at: datetime


class SubjectResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_id: UUID
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    created_at: datetime
    updated_at: datetime
    questions: list[QuestionAnalysisOut]


class ExamAnalysisDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    exam_date: date
    status: domain.ExamAnalysisStatus
    version: int
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    subjects: list[SubjectResultOut]
    report: dict[str, Any] | None = None


class ExamAnalysisReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    exam_analysis_id: UUID
    student_id: UUID
    exam_date: date
    report_data: dict[str, Any]
    created_at: datetime
    updated_at: datetime
