# from dataclasses import dataclass

# from src.shared.const import DomainEvent

# from .types import (
#     CourseId,
#     MissionId,
#     PdfImportId,
#     QuestionBatchId,
#     UnitId,
#     UserId,
# )


# @dataclass(frozen=True, kw_only=True)
# class CoursePublished(DomainEvent):
#     course_id: CourseId
#     published_by: UserId


# @dataclass(frozen=True, kw_only=True)
# class CourseArchived(DomainEvent):
#     course_id: CourseId
#     archived_by: UserId


# @dataclass(frozen=True, kw_only=True)
# class UserEnrolledInCourse(DomainEvent):
#     course_id: CourseId
#     user_id: UserId


# @dataclass(frozen=True, kw_only=True)
# class CourseMissionCompleted(DomainEvent):
#     course_id: CourseId
#     unit_id: UnitId
#     mission_id: MissionId
#     user_id: UserId


# @dataclass(frozen=True, kw_only=True)
# class CourseUnitCompleted(DomainEvent):
#     course_id: CourseId
#     unit_id: UnitId
#     user_id: UserId


# @dataclass(frozen=True, kw_only=True)
# class CourseCompleted(DomainEvent):
#     course_id: CourseId
#     user_id: UserId


# @dataclass(frozen=True, kw_only=True)
# class CoursePdfImportRequested(DomainEvent):
#     import_id: PdfImportId
#     request_version: int


# @dataclass(frozen=True, kw_only=True)
# class CoursePdfImportSucceeded(DomainEvent):
#     import_id: PdfImportId
#     batch_id: QuestionBatchId
#     request_version: int


# @dataclass(frozen=True, kw_only=True)
# class CoursePdfImportFailed(DomainEvent):
#     import_id: PdfImportId
#     request_version: int
#     attempt: int
#     reason_code: str
#     retryable: bool


# @dataclass(frozen=True, kw_only=True)
# class QuestionBatchPublished(DomainEvent):
#     batch_id: QuestionBatchId
#     import_id: PdfImportId | None


# @dataclass(frozen=True, kw_only=True)
# class CoursePdfSourceDeleted(DomainEvent):
#     import_id: PdfImportId
