# from datetime import datetime
# from typing import Annotated, Self

# from pydantic import BaseModel, Field, model_validator

# from src.shared.utils import StrippedStr

# from .... import application, domain


# class MissionDraftIn(BaseModel):
#     mission_id: domain.MissionId | None = None
#     title: Annotated[StrippedStr, Field(max_length=255)]
#     description: str | None = None
#     type_key: Annotated[StrippedStr, Field(max_length=64)]
#     early_access: bool = False
#     configuration_version: Annotated[int, Field(gt=0)] = 1
#     configuration: dict[str, domain.JsonValue] = {}
#     question_ids: tuple[domain.QuestionId, ...] = ()


# class UnitDraftIn(BaseModel):
#     unit_id: domain.UnitId | None = None
#     title: Annotated[StrippedStr, Field(max_length=255)]
#     description: str | None = None
#     early_access: bool = False
#     missions: tuple[MissionDraftIn, ...]


# class CreateCourseIn(BaseModel):
#     title: Annotated[StrippedStr, Field(max_length=255)]
#     description: str | None = None


# class ReplaceCurriculumIn(CreateCourseIn):
#     units: tuple[UnitDraftIn, ...]


# class CreateCourseOut(BaseModel):
#     course_id: domain.CourseId


# class QuestionSourceIn(BaseModel):
#     title: Annotated[StrippedStr, Field(max_length=255)]
#     edition: Annotated[StrippedStr, Field(max_length=255)] | None = None


# class QuestionSourceOut(BaseModel):
#     source_id: domain.QuestionSourceId


# class CreateBatchIn(BaseModel):
#     source_id: domain.QuestionSourceId


# class CreateBatchOut(BaseModel):
#     batch_id: domain.QuestionBatchId


# class QuestionOptionDraftIn(BaseModel):
#     option_id: domain.OptionId | None = None
#     text: Annotated[StrippedStr, Field(max_length=2000)]
#     is_correct: bool = False


# class QuestionDraftIn(BaseModel):
#     question_id: domain.QuestionId | None = None
#     prompt: Annotated[StrippedStr, Field(max_length=4000)]
#     difficulty: Annotated[StrippedStr, Field(max_length=64)]
#     page_number: Annotated[int | None, Field(gt=0)] = None
#     options: tuple[QuestionOptionDraftIn, ...]

#     @model_validator(mode="after")
#     def validate_options(self) -> Self:
#         if len(self.options) != 4:
#             raise ValueError("question requires exactly four options")
#         if sum(option.is_correct for option in self.options) != 1:
#             raise ValueError("question requires exactly one correct option")
#         return self


# class ReplaceQuestionsIn(BaseModel):
#     questions: tuple[QuestionDraftIn, ...]


# class CourseSummaryOut(BaseModel):
#     course_id: domain.CourseId
#     title: str
#     description: str | None
#     published_at: datetime


# class MissionOut(BaseModel):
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


# class UnitOut(BaseModel):
#     unit_id: domain.UnitId
#     title: str
#     description: str | None
#     order: int
#     early_access: bool
#     completed: bool
#     missions: tuple[MissionOut, ...]


# class CourseDetailOut(BaseModel):
#     course_id: domain.CourseId
#     title: str
#     description: str | None
#     status: domain.CourseStatus
#     enrolled: bool
#     completed: bool
#     units: tuple[UnitOut, ...]


# class CoursePageOut(BaseModel):
#     items: tuple[CourseSummaryOut, ...]
#     next_cursor: str | None


# class OptionOut(BaseModel):
#     option_id: domain.OptionId
#     text: str
#     order: int


# class AttemptQuestionOut(BaseModel):
#     question_id: domain.QuestionId
#     prompt: str
#     order: int
#     options: tuple[OptionOut, ...]


# class TestAttemptOut(BaseModel):
#     attempt_id: domain.TestAttemptId
#     mission_id: domain.MissionId
#     status: domain.TestAttemptStatus
#     questions: tuple[AttemptQuestionOut, ...]
#     submitted_at: datetime | None


# class TestAnswerIn(BaseModel):
#     question_id: domain.QuestionId
#     option_id: domain.OptionId


# class SubmitTestIn(BaseModel):
#     answers: tuple[TestAnswerIn, ...]

#     @model_validator(mode="after")
#     def unique_questions(self) -> Self:
#         if len({item.question_id for item in self.answers}) != len(self.answers):
#             raise ValueError("each question may be answered once")
#         return self


# class AnswerFeedbackOut(BaseModel):
#     question_id: domain.QuestionId
#     selected_option_id: domain.OptionId
#     correct_option_id: domain.OptionId
#     correct: bool


# class TestSubmissionOut(BaseModel):
#     attempt_id: domain.TestAttemptId
#     correct_count: int
#     total_count: int
#     feedback: tuple[AnswerFeedbackOut, ...]


# class PdfImportCreatedOut(BaseModel):
#     import_id: domain.PdfImportId


# class PdfImportOut(BaseModel):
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


# class ParserVersionsOut(BaseModel):
#     versions: tuple[str, ...]


# class QuestionOptionOut(BaseModel):
#     option_id: domain.OptionId
#     text: str
#     order: int
#     is_correct: bool


# class QuestionOut(BaseModel):
#     question_id: domain.QuestionId
#     prompt: str
#     difficulty: str
#     page_number: int | None
#     options: tuple[QuestionOptionOut, ...]


# class QuestionBatchOut(BaseModel):
#     batch_id: domain.QuestionBatchId
#     source_id: domain.QuestionSourceId
#     import_id: domain.PdfImportId | None
#     status: domain.QuestionBatchStatus
#     questions: tuple[QuestionOut, ...]


# def mission_draft(value: MissionDraftIn) -> application.MissionDraft:
#     return application.MissionDraft(
#         mission_id=value.mission_id,
#         title=value.title,
#         description=value.description,
#         type_key=value.type_key,
#         early_access=value.early_access,
#         configuration_version=value.configuration_version,
#         configuration=value.configuration,
#         question_ids=value.question_ids,
#     )


# def unit_draft(value: UnitDraftIn) -> application.UnitDraft:
#     return application.UnitDraft(
#         unit_id=value.unit_id,
#         title=value.title,
#         description=value.description,
#         early_access=value.early_access,
#         missions=tuple(mission_draft(item) for item in value.missions),
#     )


# def question_draft(value: QuestionDraftIn) -> application.QuestionDraft:
#     return application.QuestionDraft(
#         question_id=value.question_id,
#         prompt=value.prompt,
#         difficulty=value.difficulty,
#         page_number=value.page_number,
#         options=tuple(
#             application.QuestionOptionDraft(
#                 option_id=item.option_id,
#                 text=item.text,
#                 is_correct=item.is_correct,
#             )
#             for item in value.options
#         ),
#     )
