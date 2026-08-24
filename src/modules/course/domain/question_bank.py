# from dataclasses import dataclass
# from datetime import datetime
# from enum import StrEnum, auto

# from src.shared.const import AggregateRoot

# from . import errors, events
# from .course import normalize_text, validate_utc
# from .types import (
#     OptionId,
#     PdfImportId,
#     QuestionBatchId,
#     QuestionId,
#     QuestionSourceId,
#     UserId,
# )


# class QuestionBatchStatus(StrEnum):
#     DRAFT = auto()
#     PUBLISHED = auto()


# @dataclass(frozen=True, kw_only=True)
# class QuestionOption:
#     option_id: OptionId
#     text: str
#     order: int
#     is_correct: bool


# @dataclass(frozen=True, kw_only=True)
# class Question:
#     question_id: QuestionId
#     prompt: str
#     difficulty: str
#     page_number: int | None
#     options: tuple[QuestionOption, ...]

#     def validate(self) -> None:
#         normalize_text(self.prompt, field="question prompt", maximum=4000)
#         normalize_text(self.difficulty, field="question difficulty", maximum=64)
#         if self.page_number is not None and self.page_number < 1:
#             raise errors.InvalidQuestion("page number must be positive")
#         if len(self.options) != 4:
#             raise errors.InvalidQuestion("question requires exactly four options")
#         if [option.order for option in self.options] != [1, 2, 3, 4]:
#             raise errors.InvalidQuestion("option orders must be 1 through 4")
#         if sum(option.is_correct for option in self.options) != 1:
#             raise errors.InvalidQuestion("question requires one correct option")
#         for option in self.options:
#             normalize_text(option.text, field="option text", maximum=2000)


# class QuestionBatch(AggregateRoot):
#     def __init__(
#         self,
#         *,
#         batch_id: QuestionBatchId,
#         source_id: QuestionSourceId,
#         import_id: PdfImportId | None,
#         created_by: UserId,
#         created_at: datetime,
#     ) -> None:
#         super().__init__()
#         validate_utc(created_at)
#         self.batch_id = batch_id
#         self.source_id = source_id
#         self.import_id = import_id
#         self.status = QuestionBatchStatus.DRAFT
#         self.created_by = created_by
#         self.created_at = created_at
#         self.published_at: datetime | None = None
#         self.questions: tuple[Question, ...] = ()

#     @classmethod
#     def rehydrate(
#         cls,
#         *,
#         batch_id: QuestionBatchId,
#         source_id: QuestionSourceId,
#         import_id: PdfImportId | None,
#         status: QuestionBatchStatus,
#         created_by: UserId,
#         created_at: datetime,
#         published_at: datetime | None,
#         questions: tuple[Question, ...],
#     ) -> "QuestionBatch":
#         validate_utc(created_at)
#         if published_at is not None:
#             validate_utc(published_at)
#         if (status is QuestionBatchStatus.DRAFT) != (published_at is None):
#             raise errors.InvalidQuestion("stored question batch lifecycle is invalid")
#         instance = cls.__new__(cls)
#         AggregateRoot.__init__(instance)
#         instance.batch_id = batch_id
#         instance.source_id = source_id
#         instance.import_id = import_id
#         instance.status = status
#         instance.created_by = created_by
#         instance.created_at = created_at
#         instance.published_at = published_at
#         instance.questions = questions
#         return instance

#     def replace_questions(self, questions: tuple[Question, ...]) -> None:
#         if self.status is not QuestionBatchStatus.DRAFT:
#             raise errors.QuestionBatchNotEditable()
#         for question in questions:
#             question.validate()
#         self.questions = questions

#     def publish(self, *, at: datetime) -> None:
#         validate_utc(at)
#         if self.status is not QuestionBatchStatus.DRAFT:
#             raise errors.QuestionBatchNotEditable()
#         if not self.questions:
#             raise errors.QuestionBatchNotPublishable("batch requires a question")
#         for question in self.questions:
#             question.validate()
#         self.status = QuestionBatchStatus.PUBLISHED
#         self.published_at = at
#         self._record(
#             events.QuestionBatchPublished(
#                 batch_id=self.batch_id,
#                 import_id=self.import_id,
#                 occurred_at=at,
#             )
#         )
