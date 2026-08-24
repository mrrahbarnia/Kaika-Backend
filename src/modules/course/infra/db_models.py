# from datetime import datetime
# from typing import Any

# import sqlalchemy as sa
# import sqlalchemy.orm as so
# from sqlalchemy.dialects.postgresql import JSONB

# from src.shared.infra import BaseModel

# from ..domain import (
#     CourseId,
#     CourseStatus,
#     MissionId,
#     OptionId,
#     PdfImportId,
#     PdfImportStatus,
#     PdfSourceStatus,
#     QuestionBatchId,
#     QuestionBatchStatus,
#     QuestionId,
#     QuestionSourceId,
#     TestAttemptId,
#     TestAttemptStatus,
#     UnitId,
#     UserId,
# )


# class CourseModel(BaseModel):
#     __tablename__ = "course_courses"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "(status = 'DRAFT' AND published_at IS NULL AND archived_at IS NULL) OR "
#             "(status = 'PUBLISHED' AND published_at IS NOT NULL AND archived_at IS NULL) OR "
#             "(status = 'ARCHIVED' AND published_at IS NOT NULL AND archived_at IS NOT NULL)",
#             name="ck_course_lifecycle",
#         ),
#         sa.Index(
#             "ix_course_discovery",
#             sa.text("published_at DESC"),
#             sa.text("id DESC"),
#             postgresql_where=sa.text("status = 'PUBLISHED'"),
#         ),
#     )

#     id: so.Mapped[CourseId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     title: so.Mapped[str] = so.mapped_column(sa.String(255))
#     description: so.Mapped[str | None] = so.mapped_column(sa.Text())
#     status: so.Mapped[CourseStatus] = so.mapped_column(
#         sa.Enum(CourseStatus), index=True
#     )
#     created_by: so.Mapped[UserId] = so.mapped_column(sa.Uuid(), index=True)
#     created_at: so.Mapped[datetime]
#     published_at: so.Mapped[datetime | None]
#     archived_at: so.Mapped[datetime | None]


# class CourseUnitModel(BaseModel):
#     __tablename__ = "course_units"
#     __table_args__ = (
#         sa.CheckConstraint("position > 0", name="ck_course_unit_position_positive"),
#         sa.UniqueConstraint("course_id", "position", name="uq_course_unit_position"),
#     )

#     id: so.Mapped[UnitId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     course_id: so.Mapped[CourseId] = so.mapped_column(
#         sa.Uuid(), sa.ForeignKey("course_courses.id", ondelete="CASCADE")
#     )
#     title: so.Mapped[str] = so.mapped_column(sa.String(255))
#     description: so.Mapped[str | None] = so.mapped_column(sa.Text())
#     position: so.Mapped[int]
#     early_access: so.Mapped[bool]


# class CourseMissionModel(BaseModel):
#     __tablename__ = "course_missions"
#     __table_args__ = (
#         sa.CheckConstraint("position > 0", name="ck_course_mission_position_positive"),
#         sa.CheckConstraint(
#             "configuration_version > 0",
#             name="ck_course_mission_configuration_version_positive",
#         ),
#         sa.UniqueConstraint("unit_id", "position", name="uq_course_mission_position"),
#     )

#     id: so.Mapped[MissionId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     unit_id: so.Mapped[UnitId] = so.mapped_column(
#         sa.Uuid(), sa.ForeignKey("course_units.id", ondelete="CASCADE")
#     )
#     title: so.Mapped[str] = so.mapped_column(sa.String(255))
#     description: so.Mapped[str | None] = so.mapped_column(sa.Text())
#     position: so.Mapped[int]
#     type_key: so.Mapped[str] = so.mapped_column(sa.String(64), index=True)
#     early_access: so.Mapped[bool]
#     configuration_version: so.Mapped[int]
#     configuration: so.Mapped[dict[str, Any]] = so.mapped_column(JSONB)


# class QuestionSourceModel(BaseModel):
#     __tablename__ = "course_question_sources"

#     id: so.Mapped[QuestionSourceId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     title: so.Mapped[str] = so.mapped_column(sa.String(255))
#     edition: so.Mapped[str | None] = so.mapped_column(sa.String(255))
#     created_by: so.Mapped[UserId] = so.mapped_column(sa.Uuid())
#     created_at: so.Mapped[datetime]


# class PdfImportModel(BaseModel):
#     __tablename__ = "course_pdf_imports"
#     __table_args__ = (
#         sa.CheckConstraint("size_bytes > 0", name="ck_course_pdf_size_positive"),
#         sa.CheckConstraint(
#             "request_version > 0", name="ck_course_pdf_request_positive"
#         ),
#         sa.CheckConstraint(
#             "attempt_count >= 0", name="ck_course_pdf_attempt_nonnegative"
#         ),
#         sa.CheckConstraint(
#             "(status = 'FAILED' AND last_error_code IS NOT NULL) OR "
#             "(status <> 'FAILED' AND last_error_code IS NULL)",
#             name="ck_course_pdf_error_state",
#         ),
#         sa.CheckConstraint(
#             "(source_status = 'DELETED' AND deleted_at IS NOT NULL) OR "
#             "(source_status <> 'DELETED' AND deleted_at IS NULL)",
#             name="ck_course_pdf_source_state",
#         ),
#     )

#     id: so.Mapped[PdfImportId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     source_id: so.Mapped[QuestionSourceId] = so.mapped_column(
#         sa.Uuid(), sa.ForeignKey("course_question_sources.id", ondelete="RESTRICT")
#     )
#     object_key: so.Mapped[str] = so.mapped_column(sa.String(1024), unique=True)
#     original_filename: so.Mapped[str] = so.mapped_column(sa.String(255))
#     size_bytes: so.Mapped[int] = so.mapped_column(sa.BigInteger())
#     sha256: so.Mapped[str] = so.mapped_column(sa.String(64))
#     parser_version: so.Mapped[str] = so.mapped_column(sa.String(128))
#     status: so.Mapped[PdfImportStatus] = so.mapped_column(
#         sa.Enum(PdfImportStatus), index=True
#     )
#     source_status: so.Mapped[PdfSourceStatus] = so.mapped_column(
#         sa.Enum(PdfSourceStatus)
#     )
#     request_version: so.Mapped[int]
#     attempt_count: so.Mapped[int]
#     last_error_code: so.Mapped[str | None] = so.mapped_column(sa.String(64))
#     retryable: so.Mapped[bool]
#     created_by: so.Mapped[UserId] = so.mapped_column(sa.Uuid())
#     created_at: so.Mapped[datetime]
#     updated_at: so.Mapped[datetime]
#     deleted_at: so.Mapped[datetime | None]


# class QuestionBatchModel(BaseModel):
#     __tablename__ = "course_question_batches"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "(status = 'DRAFT' AND published_at IS NULL) OR "
#             "(status = 'PUBLISHED' AND published_at IS NOT NULL)",
#             name="ck_course_question_batch_lifecycle",
#         ),
#     )

#     id: so.Mapped[QuestionBatchId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     source_id: so.Mapped[QuestionSourceId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_question_sources.id", ondelete="RESTRICT"),
#         index=True,
#     )
#     import_id: so.Mapped[PdfImportId | None] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_pdf_imports.id", ondelete="RESTRICT"),
#         unique=True,
#     )
#     status: so.Mapped[QuestionBatchStatus] = so.mapped_column(
#         sa.Enum(QuestionBatchStatus), index=True
#     )
#     created_by: so.Mapped[UserId] = so.mapped_column(sa.Uuid())
#     created_at: so.Mapped[datetime]
#     published_at: so.Mapped[datetime | None]


# class QuestionModel(BaseModel):
#     __tablename__ = "course_questions"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "page_number IS NULL OR page_number > 0",
#             name="ck_course_question_page_positive",
#         ),
#     )

#     id: so.Mapped[QuestionId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     batch_id: so.Mapped[QuestionBatchId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_question_batches.id", ondelete="CASCADE"),
#         index=True,
#     )
#     prompt: so.Mapped[str] = so.mapped_column(sa.Text())
#     difficulty: so.Mapped[str] = so.mapped_column(sa.String(64), index=True)
#     page_number: so.Mapped[int | None]


# class QuestionOptionModel(BaseModel):
#     __tablename__ = "course_question_options"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "position BETWEEN 1 AND 4", name="ck_course_option_position"
#         ),
#         sa.UniqueConstraint(
#             "question_id", "position", name="uq_course_option_position"
#         ),
#         sa.Index(
#             "uq_course_question_correct_option",
#             "question_id",
#             unique=True,
#             postgresql_where=sa.text("is_correct"),
#         ),
#     )

#     id: so.Mapped[OptionId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     question_id: so.Mapped[QuestionId] = so.mapped_column(
#         sa.Uuid(), sa.ForeignKey("course_questions.id", ondelete="CASCADE")
#     )
#     text: so.Mapped[str] = so.mapped_column(sa.Text())
#     position: so.Mapped[int]
#     is_correct: so.Mapped[bool]


# class MissionQuestionModel(BaseModel):
#     __tablename__ = "course_mission_questions"
#     __table_args__ = (
#         sa.CheckConstraint("position > 0", name="ck_course_mission_question_position"),
#         sa.UniqueConstraint(
#             "mission_id", "position", name="uq_course_mission_question_position"
#         ),
#     )

#     mission_id: so.Mapped[MissionId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_missions.id", ondelete="CASCADE"),
#         primary_key=True,
#     )
#     question_id: so.Mapped[QuestionId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_questions.id", ondelete="RESTRICT"),
#         primary_key=True,
#     )
#     position: so.Mapped[int]


# class LearnerCourseProgressModel(BaseModel):
#     __tablename__ = "course_learner_progress"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "completed_at IS NULL OR enrolled_at IS NOT NULL",
#             name="ck_course_completion_requires_enrollment",
#         ),
#         sa.Index("ix_course_learner_progress_user", "user_id", "course_id"),
#     )

#     course_id: so.Mapped[CourseId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_courses.id", ondelete="RESTRICT"),
#         primary_key=True,
#     )
#     user_id: so.Mapped[UserId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     created_at: so.Mapped[datetime]
#     enrolled_at: so.Mapped[datetime | None]
#     completed_at: so.Mapped[datetime | None]


# class MissionCompletionModel(BaseModel):
#     __tablename__ = "course_mission_completions"
#     __table_args__ = (
#         sa.Index("ix_course_mission_completions_user", "user_id", "mission_id"),
#     )

#     mission_id: so.Mapped[MissionId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_missions.id", ondelete="RESTRICT"),
#         primary_key=True,
#     )
#     user_id: so.Mapped[UserId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     completed_at: so.Mapped[datetime]


# class UnitCompletionModel(BaseModel):
#     __tablename__ = "course_unit_completions"
#     __table_args__ = (
#         sa.Index("ix_course_unit_completions_user", "user_id", "unit_id"),
#     )

#     unit_id: so.Mapped[UnitId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_units.id", ondelete="RESTRICT"),
#         primary_key=True,
#     )
#     user_id: so.Mapped[UserId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     completed_at: so.Mapped[datetime]


# class TestAttemptModel(BaseModel):
#     __tablename__ = "course_test_attempts"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "(status = 'OPEN' AND submitted_at IS NULL AND correct_count IS NULL) OR "
#             "(status = 'SUBMITTED' AND submitted_at IS NOT NULL AND correct_count IS NOT NULL)",
#             name="ck_course_test_attempt_lifecycle",
#         ),
#         sa.Index(
#             "uq_course_open_attempt",
#             "user_id",
#             "mission_id",
#             unique=True,
#             postgresql_where=sa.text("status = 'OPEN'"),
#         ),
#     )

#     id: so.Mapped[TestAttemptId] = so.mapped_column(sa.Uuid(), primary_key=True)
#     mission_id: so.Mapped[MissionId] = so.mapped_column(
#         sa.Uuid(), sa.ForeignKey("course_missions.id", ondelete="RESTRICT"), index=True
#     )
#     user_id: so.Mapped[UserId] = so.mapped_column(sa.Uuid(), index=True)
#     status: so.Mapped[TestAttemptStatus] = so.mapped_column(sa.Enum(TestAttemptStatus))
#     created_at: so.Mapped[datetime]
#     submitted_at: so.Mapped[datetime | None]
#     correct_count: so.Mapped[int | None]


# class TestAttemptQuestionModel(BaseModel):
#     __tablename__ = "course_test_attempt_questions"
#     __table_args__ = (
#         sa.CheckConstraint("position > 0", name="ck_course_attempt_question_position"),
#         sa.UniqueConstraint(
#             "attempt_id", "position", name="uq_course_attempt_question_position"
#         ),
#     )

#     attempt_id: so.Mapped[TestAttemptId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_test_attempts.id", ondelete="CASCADE"),
#         primary_key=True,
#     )
#     question_id: so.Mapped[QuestionId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_questions.id", ondelete="RESTRICT"),
#         primary_key=True,
#     )
#     position: so.Mapped[int]


# class TestAttemptAnswerModel(BaseModel):
#     __tablename__ = "course_test_attempt_answers"

#     attempt_id: so.Mapped[TestAttemptId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_test_attempts.id", ondelete="CASCADE"),
#         primary_key=True,
#     )
#     question_id: so.Mapped[QuestionId] = so.mapped_column(
#         sa.Uuid(),
#         sa.ForeignKey("course_questions.id", ondelete="RESTRICT"),
#         primary_key=True,
#     )
#     option_id: so.Mapped[OptionId] = so.mapped_column(
#         sa.Uuid(), sa.ForeignKey("course_question_options.id", ondelete="RESTRICT")
#     )
