# from dataclasses import dataclass
# from datetime import datetime
# from typing import Generic, TypeVar

# from .. import domain


# @dataclass(frozen=True)
# class ActorContext:
#     user_id: domain.UserId
#     is_platform_admin: bool


# @dataclass(frozen=True, kw_only=True)
# class MissionDraft:
#     mission_id: domain.MissionId | None
#     title: str
#     description: str | None
#     type_key: str
#     early_access: bool
#     configuration_version: int
#     configuration: dict[str, domain.JsonValue]
#     question_ids: tuple[domain.QuestionId, ...] = ()


# @dataclass(frozen=True, kw_only=True)
# class UnitDraft:
#     unit_id: domain.UnitId | None
#     title: str
#     description: str | None
#     early_access: bool
#     missions: tuple[MissionDraft, ...]


# @dataclass(frozen=True, kw_only=True)
# class QuestionOptionDraft:
#     option_id: domain.OptionId | None
#     text: str
#     is_correct: bool


# @dataclass(frozen=True, kw_only=True)
# class QuestionDraft:
#     question_id: domain.QuestionId | None
#     prompt: str
#     difficulty: str
#     page_number: int | None
#     options: tuple[QuestionOptionDraft, ...]


# @dataclass(frozen=True)
# class CourseSummary:
#     course_id: domain.CourseId
#     title: str
#     description: str | None
#     published_at: datetime


# @dataclass(frozen=True)
# class MissionView:
#     mission_id: domain.MissionId
#     title: str
#     description: str | None
#     order: int
#     type_key: str
#     early_access: bool
#     configuration_version: int
#     configuration: dict[str, domain.JsonValue] | None
#     question_ids: tuple[domain.QuestionId, ...] | None
#     accessible: bool
#     completed: bool


# @dataclass(frozen=True)
# class UnitView:
#     unit_id: domain.UnitId
#     title: str
#     description: str | None
#     order: int
#     early_access: bool
#     completed: bool
#     missions: tuple[MissionView, ...]


# @dataclass(frozen=True)
# class CourseDetail:
#     course_id: domain.CourseId
#     title: str
#     description: str | None
#     status: domain.CourseStatus
#     enrolled: bool
#     completed: bool
#     units: tuple[UnitView, ...]


# @dataclass(frozen=True)
# class OptionView:
#     option_id: domain.OptionId
#     text: str
#     order: int


# @dataclass(frozen=True)
# class AttemptQuestionView:
#     question_id: domain.QuestionId
#     prompt: str
#     order: int
#     options: tuple[OptionView, ...]


# @dataclass(frozen=True)
# class TestAttemptView:
#     attempt_id: domain.TestAttemptId
#     mission_id: domain.MissionId
#     status: domain.TestAttemptStatus
#     questions: tuple[AttemptQuestionView, ...]
#     submitted_at: datetime | None


# @dataclass(frozen=True)
# class AnswerFeedback:
#     question_id: domain.QuestionId
#     selected_option_id: domain.OptionId
#     correct_option_id: domain.OptionId
#     correct: bool


# @dataclass(frozen=True)
# class TestSubmissionResult:
#     attempt_id: domain.TestAttemptId
#     correct_count: int
#     total_count: int
#     feedback: tuple[AnswerFeedback, ...]


# @dataclass(frozen=True)
# class PdfImportView:
#     import_id: domain.PdfImportId
#     source_id: domain.QuestionSourceId
#     filename: str
#     parser_version: str
#     status: domain.PdfImportStatus
#     source_status: domain.PdfSourceStatus
#     request_version: int
#     attempt_count: int
#     last_error_code: str | None
#     retryable: bool
#     batch_id: domain.QuestionBatchId | None
#     created_at: datetime
#     updated_at: datetime


# T = TypeVar("T")


# @dataclass(frozen=True)
# class CursorPage(Generic[T]):
#     items: tuple[T, ...]
#     next_cursor: str | None
