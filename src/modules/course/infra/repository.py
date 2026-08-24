# from collections.abc import Mapping, Sequence
# from datetime import datetime
# from typing import cast

# import sqlalchemy as sa
# from sqlalchemy.dialects.postgresql import insert as pg_insert
# from sqlalchemy.ext.asyncio import AsyncSession

# from src.shared.const import DBLock

# from .. import domain
# from .db_models import (
#     CourseMissionModel,
#     CourseModel,
#     CourseUnitModel,
#     LearnerCourseProgressModel,
#     MissionCompletionModel,
#     MissionQuestionModel,
#     PdfImportModel,
#     QuestionBatchModel,
#     QuestionModel,
#     QuestionOptionModel,
#     QuestionSourceModel,
#     TestAttemptAnswerModel,
#     TestAttemptModel,
#     TestAttemptQuestionModel,
#     UnitCompletionModel,
# )


# class CourseRepository:
#     async def add(self, session: AsyncSession, course: domain.Course) -> None:
#         await session.execute(
#             sa.insert(CourseModel).values(
#                 {
#                     CourseModel.id: course.course_id,
#                     CourseModel.title: course.title,
#                     CourseModel.description: course.description,
#                     CourseModel.status: course.status,
#                     CourseModel.created_by: course.created_by,
#                     CourseModel.created_at: course.created_at,
#                     CourseModel.published_at: course.published_at,
#                     CourseModel.archived_at: course.archived_at,
#                 }
#             )
#         )

#     async def get_by_id(
#         self,
#         session: AsyncSession,
#         course_id: domain.CourseId,
#         *,
#         db_lock: DBLock | None = None,
#     ) -> domain.Course | None:
#         statement = sa.select(CourseModel).where(CourseModel.id == course_id)
#         if db_lock is not None and db_lock.is_active:
#             await session.execute(
#                 sa.select(
#                     sa.func.set_config(
#                         "lock_timeout", f"{db_lock.timeout_second}s", True
#                     )
#                 )
#             )
#             statement = statement.with_for_update(skip_locked=db_lock.skip_locked)
#         model = await session.scalar(statement)
#         if model is None:
#             return None
#         return await self._course(session, model)

#     async def update(self, session: AsyncSession, course: domain.Course) -> None:
#         await session.execute(
#             sa.update(CourseModel)
#             .where(CourseModel.id == course.course_id)
#             .values(
#                 {
#                     CourseModel.title: course.title,
#                     CourseModel.description: course.description,
#                     CourseModel.status: course.status,
#                     CourseModel.published_at: course.published_at,
#                     CourseModel.archived_at: course.archived_at,
#                 }
#             )
#         )

#     async def replace_curriculum(
#         self, session: AsyncSession, course: domain.Course
#     ) -> None:
#         await session.execute(
#             sa.delete(CourseUnitModel).where(
#                 CourseUnitModel.course_id == course.course_id
#             )
#         )
#         if not course.units:
#             return
#         await session.execute(
#             sa.insert(CourseUnitModel).values(
#                 [
#                     {
#                         CourseUnitModel.id: unit.unit_id,
#                         CourseUnitModel.course_id: course.course_id,
#                         CourseUnitModel.title: unit.title,
#                         CourseUnitModel.description: unit.description,
#                         CourseUnitModel.position: unit.order,
#                         CourseUnitModel.early_access: unit.early_access,
#                     }
#                     for unit in course.units
#                 ]
#             )
#         )
#         missions = [mission for unit in course.units for mission in unit.missions]
#         if missions:
#             unit_by_mission = {
#                 mission.mission_id: unit.unit_id
#                 for unit in course.units
#                 for mission in unit.missions
#             }
#             await session.execute(
#                 sa.insert(CourseMissionModel).values(
#                     [
#                         {
#                             CourseMissionModel.id: mission.mission_id,
#                             CourseMissionModel.unit_id: unit_by_mission[
#                                 mission.mission_id
#                             ],
#                             CourseMissionModel.title: mission.title,
#                             CourseMissionModel.description: mission.description,
#                             CourseMissionModel.position: mission.order,
#                             CourseMissionModel.type_key: mission.type_key,
#                             CourseMissionModel.early_access: mission.early_access,
#                             CourseMissionModel.configuration_version: mission.configuration_version,
#                             CourseMissionModel.configuration: mission.configuration,
#                         }
#                         for mission in missions
#                     ]
#                 )
#             )

#     async def list_published(
#         self,
#         session: AsyncSession,
#         *,
#         cursor: tuple[datetime, domain.CourseId] | None,
#         limit: int,
#     ) -> Sequence[CourseModel]:
#         statement = sa.select(CourseModel).where(
#             CourseModel.status == domain.CourseStatus.PUBLISHED
#         )
#         if cursor is not None:
#             statement = statement.where(
#                 sa.or_(
#                     CourseModel.published_at < cursor[0],
#                     sa.and_(
#                         CourseModel.published_at == cursor[0],
#                         CourseModel.id < cursor[1],
#                     ),
#                 )
#             )
#         return (
#             await session.scalars(
#                 statement.order_by(
#                     CourseModel.published_at.desc(), CourseModel.id.desc()
#                 ).limit(limit + 1)
#             )
#         ).all()

#     async def test_question_counts(
#         self, session: AsyncSession, mission_ids: Sequence[domain.MissionId]
#     ) -> dict[domain.MissionId, int]:
#         if not mission_ids:
#             return {}
#         rows = (
#             await session.execute(
#                 sa.select(
#                     MissionQuestionModel.mission_id,
#                     sa.func.count(MissionQuestionModel.question_id),
#                 )
#                 .join(
#                     QuestionModel,
#                     QuestionModel.id == MissionQuestionModel.question_id,
#                 )
#                 .join(
#                     QuestionBatchModel,
#                     QuestionBatchModel.id == QuestionModel.batch_id,
#                 )
#                 .where(
#                     MissionQuestionModel.mission_id.in_(mission_ids),
#                     QuestionBatchModel.status == domain.QuestionBatchStatus.PUBLISHED,
#                 )
#                 .group_by(MissionQuestionModel.mission_id)
#             )
#         ).all()
#         return {domain.MissionId(mission_id): count for mission_id, count in rows}

#     async def assign_questions(
#         self,
#         session: AsyncSession,
#         *,
#         mission_id: domain.MissionId,
#         question_ids: Sequence[domain.QuestionId],
#     ) -> None:
#         await session.execute(
#             sa.delete(MissionQuestionModel).where(
#                 MissionQuestionModel.mission_id == mission_id
#             )
#         )
#         if question_ids:
#             await session.execute(
#                 sa.insert(MissionQuestionModel).values(
#                     [
#                         {
#                             MissionQuestionModel.mission_id: mission_id,
#                             MissionQuestionModel.question_id: question_id,
#                             MissionQuestionModel.position: position,
#                         }
#                         for position, question_id in enumerate(question_ids, start=1)
#                     ]
#                 )
#             )

#     async def published_question_ids(
#         self, session: AsyncSession, question_ids: Sequence[domain.QuestionId]
#     ) -> frozenset[domain.QuestionId]:
#         if not question_ids:
#             return frozenset()
#         rows = await session.scalars(
#             sa.select(QuestionModel.id)
#             .join(QuestionBatchModel, QuestionBatchModel.id == QuestionModel.batch_id)
#             .where(
#                 QuestionModel.id.in_(question_ids),
#                 QuestionBatchModel.status == domain.QuestionBatchStatus.PUBLISHED,
#             )
#         )
#         return frozenset(domain.QuestionId(item) for item in rows)

#     async def mission_context(
#         self, session: AsyncSession, mission_id: domain.MissionId
#     ) -> tuple[domain.Course, domain.Unit, domain.Mission] | None:
#         row = (
#             await session.execute(
#                 sa.select(CourseMissionModel, CourseUnitModel, CourseModel)
#                 .join(CourseUnitModel, CourseUnitModel.id == CourseMissionModel.unit_id)
#                 .join(CourseModel, CourseModel.id == CourseUnitModel.course_id)
#                 .where(CourseMissionModel.id == mission_id)
#             )
#         ).one_or_none()
#         if row is None:
#             return None
#         course = await self._course(session, row.CourseModel)
#         unit = next(
#             item for item in course.units if item.unit_id == row.CourseUnitModel.id
#         )
#         mission = next(item for item in unit.missions if item.mission_id == mission_id)
#         return course, unit, mission

#     async def ensure_progress(
#         self,
#         session: AsyncSession,
#         *,
#         course_id: domain.CourseId,
#         user_id: domain.UserId,
#         at: datetime,
#     ) -> None:
#         statement = pg_insert(LearnerCourseProgressModel).values(
#             {
#                 LearnerCourseProgressModel.course_id: course_id,
#                 LearnerCourseProgressModel.user_id: user_id,
#                 LearnerCourseProgressModel.created_at: at,
#                 LearnerCourseProgressModel.enrolled_at: None,
#                 LearnerCourseProgressModel.completed_at: None,
#             }
#         )
#         await session.execute(
#             statement.on_conflict_do_nothing(
#                 index_elements=[
#                     LearnerCourseProgressModel.course_id,
#                     LearnerCourseProgressModel.user_id,
#                 ]
#             )
#         )

#     async def get_progress(
#         self,
#         session: AsyncSession,
#         *,
#         course_id: domain.CourseId,
#         user_id: domain.UserId,
#         lock: bool = False,
#     ) -> LearnerCourseProgressModel | None:
#         statement = sa.select(LearnerCourseProgressModel).where(
#             LearnerCourseProgressModel.course_id == course_id,
#             LearnerCourseProgressModel.user_id == user_id,
#         )
#         if lock:
#             statement = statement.with_for_update()
#         return cast(LearnerCourseProgressModel | None, await session.scalar(statement))

#     async def enroll(
#         self,
#         session: AsyncSession,
#         *,
#         course_id: domain.CourseId,
#         user_id: domain.UserId,
#         at: datetime,
#     ) -> bool:
#         result = await session.execute(
#             sa.update(LearnerCourseProgressModel)
#             .where(
#                 LearnerCourseProgressModel.course_id == course_id,
#                 LearnerCourseProgressModel.user_id == user_id,
#                 LearnerCourseProgressModel.enrolled_at.is_(None),
#             )
#             .values({LearnerCourseProgressModel.enrolled_at: at})
#             .returning(LearnerCourseProgressModel.course_id)
#         )
#         return result.scalar_one_or_none() is not None

#     async def completed_ids(
#         self,
#         session: AsyncSession,
#         *,
#         course: domain.Course,
#         user_id: domain.UserId,
#     ) -> tuple[frozenset[domain.UnitId], frozenset[domain.MissionId]]:
#         unit_ids = [unit.unit_id for unit in course.units]
#         mission_ids = [
#             mission.mission_id for unit in course.units for mission in unit.missions
#         ]
#         completed_units = (
#             (
#                 await session.scalars(
#                     sa.select(UnitCompletionModel.unit_id).where(
#                         UnitCompletionModel.user_id == user_id,
#                         UnitCompletionModel.unit_id.in_(unit_ids),
#                     )
#                 )
#             ).all()
#             if unit_ids
#             else []
#         )
#         completed_missions = (
#             (
#                 await session.scalars(
#                     sa.select(MissionCompletionModel.mission_id).where(
#                         MissionCompletionModel.user_id == user_id,
#                         MissionCompletionModel.mission_id.in_(mission_ids),
#                     )
#                 )
#             ).all()
#             if mission_ids
#             else []
#         )
#         return (
#             frozenset(domain.UnitId(item) for item in completed_units),
#             frozenset(domain.MissionId(item) for item in completed_missions),
#         )

#     async def record_mission_completion(
#         self,
#         session: AsyncSession,
#         *,
#         mission_id: domain.MissionId,
#         user_id: domain.UserId,
#         at: datetime,
#     ) -> bool:
#         statement = pg_insert(MissionCompletionModel).values(
#             {
#                 MissionCompletionModel.mission_id: mission_id,
#                 MissionCompletionModel.user_id: user_id,
#                 MissionCompletionModel.completed_at: at,
#             }
#         )
#         result = await session.execute(
#             statement.on_conflict_do_nothing(
#                 index_elements=[
#                     MissionCompletionModel.mission_id,
#                     MissionCompletionModel.user_id,
#                 ]
#             ).returning(MissionCompletionModel.mission_id)
#         )
#         return result.scalar_one_or_none() is not None

#     async def record_unit_completion(
#         self,
#         session: AsyncSession,
#         *,
#         unit_id: domain.UnitId,
#         user_id: domain.UserId,
#         at: datetime,
#     ) -> bool:
#         statement = pg_insert(UnitCompletionModel).values(
#             {
#                 UnitCompletionModel.unit_id: unit_id,
#                 UnitCompletionModel.user_id: user_id,
#                 UnitCompletionModel.completed_at: at,
#             }
#         )
#         result = await session.execute(
#             statement.on_conflict_do_nothing(
#                 index_elements=[
#                     UnitCompletionModel.unit_id,
#                     UnitCompletionModel.user_id,
#                 ]
#             ).returning(UnitCompletionModel.unit_id)
#         )
#         return result.scalar_one_or_none() is not None

#     async def complete_course(
#         self,
#         session: AsyncSession,
#         *,
#         course_id: domain.CourseId,
#         user_id: domain.UserId,
#         at: datetime,
#     ) -> bool:
#         result = await session.execute(
#             sa.update(LearnerCourseProgressModel)
#             .where(
#                 LearnerCourseProgressModel.course_id == course_id,
#                 LearnerCourseProgressModel.user_id == user_id,
#                 LearnerCourseProgressModel.enrolled_at.is_not(None),
#                 LearnerCourseProgressModel.completed_at.is_(None),
#             )
#             .values({LearnerCourseProgressModel.completed_at: at})
#             .returning(LearnerCourseProgressModel.course_id)
#         )
#         return result.scalar_one_or_none() is not None

#     async def add_source(
#         self,
#         session: AsyncSession,
#         *,
#         source_id: domain.QuestionSourceId,
#         title: str,
#         edition: str | None,
#         created_by: domain.UserId,
#         at: datetime,
#     ) -> None:
#         await session.execute(
#             sa.insert(QuestionSourceModel).values(
#                 {
#                     QuestionSourceModel.id: source_id,
#                     QuestionSourceModel.title: title,
#                     QuestionSourceModel.edition: edition,
#                     QuestionSourceModel.created_by: created_by,
#                     QuestionSourceModel.created_at: at,
#                 }
#             )
#         )

#     async def source_exists(
#         self, session: AsyncSession, source_id: domain.QuestionSourceId
#     ) -> bool:
#         return (
#             await session.scalar(
#                 sa.select(QuestionSourceModel.id).where(
#                     QuestionSourceModel.id == source_id
#                 )
#             )
#         ) is not None

#     async def add_batch(
#         self, session: AsyncSession, batch: domain.QuestionBatch
#     ) -> None:
#         await session.execute(
#             sa.insert(QuestionBatchModel).values(
#                 {
#                     QuestionBatchModel.id: batch.batch_id,
#                     QuestionBatchModel.source_id: batch.source_id,
#                     QuestionBatchModel.import_id: batch.import_id,
#                     QuestionBatchModel.status: batch.status,
#                     QuestionBatchModel.created_by: batch.created_by,
#                     QuestionBatchModel.created_at: batch.created_at,
#                     QuestionBatchModel.published_at: batch.published_at,
#                 }
#             )
#         )

#     async def get_batch(
#         self,
#         session: AsyncSession,
#         batch_id: domain.QuestionBatchId,
#         *,
#         lock: bool = False,
#     ) -> domain.QuestionBatch | None:
#         statement = sa.select(QuestionBatchModel).where(
#             QuestionBatchModel.id == batch_id
#         )
#         if lock:
#             statement = statement.with_for_update()
#         model = await session.scalar(statement)
#         if model is None:
#             return None
#         return await self._batch(session, model)

#     async def update_batch(
#         self, session: AsyncSession, batch: domain.QuestionBatch
#     ) -> None:
#         await session.execute(
#             sa.update(QuestionBatchModel)
#             .where(QuestionBatchModel.id == batch.batch_id)
#             .values(
#                 {
#                     QuestionBatchModel.status: batch.status,
#                     QuestionBatchModel.published_at: batch.published_at,
#                 }
#             )
#         )

#     async def replace_questions(
#         self, session: AsyncSession, batch: domain.QuestionBatch
#     ) -> None:
#         await session.execute(
#             sa.delete(QuestionModel).where(QuestionModel.batch_id == batch.batch_id)
#         )
#         if not batch.questions:
#             return
#         await session.execute(
#             sa.insert(QuestionModel).values(
#                 [
#                     {
#                         QuestionModel.id: question.question_id,
#                         QuestionModel.batch_id: batch.batch_id,
#                         QuestionModel.prompt: question.prompt,
#                         QuestionModel.difficulty: question.difficulty,
#                         QuestionModel.page_number: question.page_number,
#                     }
#                     for question in batch.questions
#                 ]
#             )
#         )
#         await session.execute(
#             sa.insert(QuestionOptionModel).values(
#                 [
#                     {
#                         QuestionOptionModel.id: option.option_id,
#                         QuestionOptionModel.question_id: question.question_id,
#                         QuestionOptionModel.text: option.text,
#                         QuestionOptionModel.position: option.order,
#                         QuestionOptionModel.is_correct: option.is_correct,
#                     }
#                     for question in batch.questions
#                     for option in question.options
#                 ]
#             )
#         )

#     async def add_attempt(
#         self,
#         session: AsyncSession,
#         *,
#         attempt_id: domain.TestAttemptId,
#         mission_id: domain.MissionId,
#         user_id: domain.UserId,
#         question_ids: Sequence[domain.QuestionId],
#         at: datetime,
#     ) -> None:
#         await session.execute(
#             sa.insert(TestAttemptModel).values(
#                 {
#                     TestAttemptModel.id: attempt_id,
#                     TestAttemptModel.mission_id: mission_id,
#                     TestAttemptModel.user_id: user_id,
#                     TestAttemptModel.status: domain.TestAttemptStatus.OPEN,
#                     TestAttemptModel.created_at: at,
#                     TestAttemptModel.submitted_at: None,
#                     TestAttemptModel.correct_count: None,
#                 }
#             )
#         )
#         await session.execute(
#             sa.insert(TestAttemptQuestionModel).values(
#                 [
#                     {
#                         TestAttemptQuestionModel.attempt_id: attempt_id,
#                         TestAttemptQuestionModel.question_id: question_id,
#                         TestAttemptQuestionModel.position: position,
#                     }
#                     for position, question_id in enumerate(question_ids, start=1)
#                 ]
#             )
#         )

#     async def mission_question_ids(
#         self, session: AsyncSession, mission_id: domain.MissionId
#     ) -> tuple[domain.QuestionId, ...]:
#         rows = await session.scalars(
#             sa.select(MissionQuestionModel.question_id)
#             .where(MissionQuestionModel.mission_id == mission_id)
#             .order_by(MissionQuestionModel.position)
#         )
#         return tuple(domain.QuestionId(item) for item in rows)

#     async def course_question_assignments(
#         self, session: AsyncSession, mission_ids: Sequence[domain.MissionId]
#     ) -> Mapping[domain.MissionId, tuple[domain.QuestionId, ...]]:
#         if not mission_ids:
#             return {}
#         rows = (
#             await session.execute(
#                 sa.select(
#                     MissionQuestionModel.mission_id,
#                     MissionQuestionModel.question_id,
#                 )
#                 .where(MissionQuestionModel.mission_id.in_(mission_ids))
#                 .order_by(
#                     MissionQuestionModel.mission_id,
#                     MissionQuestionModel.position,
#                 )
#             )
#         ).all()
#         assignments: dict[domain.MissionId, list[domain.QuestionId]] = {}
#         for mission_id, question_id in rows:
#             assignments.setdefault(domain.MissionId(mission_id), []).append(
#                 domain.QuestionId(question_id)
#             )
#         return {key: tuple(value) for key, value in assignments.items()}

#     async def get_attempt(
#         self,
#         session: AsyncSession,
#         attempt_id: domain.TestAttemptId,
#         *,
#         lock: bool = False,
#     ) -> TestAttemptModel | None:
#         statement = sa.select(TestAttemptModel).where(TestAttemptModel.id == attempt_id)
#         if lock:
#             statement = statement.with_for_update()
#         return cast(TestAttemptModel | None, await session.scalar(statement))

#     async def attempt_question_ids(
#         self, session: AsyncSession, attempt_id: domain.TestAttemptId
#     ) -> tuple[domain.QuestionId, ...]:
#         rows = await session.scalars(
#             sa.select(TestAttemptQuestionModel.question_id)
#             .where(TestAttemptQuestionModel.attempt_id == attempt_id)
#             .order_by(TestAttemptQuestionModel.position)
#         )
#         return tuple(domain.QuestionId(item) for item in rows)

#     async def question_options(
#         self, session: AsyncSession, question_ids: Sequence[domain.QuestionId]
#     ) -> Mapping[domain.QuestionId, tuple[domain.QuestionOption, ...]]:
#         if not question_ids:
#             return {}
#         rows = (
#             await session.scalars(
#                 sa.select(QuestionOptionModel)
#                 .where(QuestionOptionModel.question_id.in_(question_ids))
#                 .order_by(QuestionOptionModel.question_id, QuestionOptionModel.position)
#             )
#         ).all()
#         result: dict[domain.QuestionId, list[domain.QuestionOption]] = {}
#         for row in rows:
#             result.setdefault(domain.QuestionId(row.question_id), []).append(
#                 domain.QuestionOption(
#                     option_id=domain.OptionId(row.id),
#                     text=row.text,
#                     order=row.position,
#                     is_correct=row.is_correct,
#                 )
#             )
#         return {key: tuple(value) for key, value in result.items()}

#     async def question_models(
#         self, session: AsyncSession, question_ids: Sequence[domain.QuestionId]
#     ) -> Mapping[domain.QuestionId, QuestionModel]:
#         if not question_ids:
#             return {}
#         rows = (
#             await session.scalars(
#                 sa.select(QuestionModel).where(QuestionModel.id.in_(question_ids))
#             )
#         ).all()
#         return {domain.QuestionId(row.id): row for row in rows}

#     async def existing_answers(
#         self, session: AsyncSession, attempt_id: domain.TestAttemptId
#     ) -> dict[domain.QuestionId, domain.OptionId]:
#         rows = (
#             await session.execute(
#                 sa.select(
#                     TestAttemptAnswerModel.question_id,
#                     TestAttemptAnswerModel.option_id,
#                 ).where(TestAttemptAnswerModel.attempt_id == attempt_id)
#             )
#         ).all()
#         return {
#             domain.QuestionId(question_id): domain.OptionId(option_id)
#             for question_id, option_id in rows
#         }

#     async def submit_attempt(
#         self,
#         session: AsyncSession,
#         *,
#         attempt_id: domain.TestAttemptId,
#         answers: Mapping[domain.QuestionId, domain.OptionId],
#         correct_count: int,
#         at: datetime,
#     ) -> None:
#         await session.execute(
#             sa.insert(TestAttemptAnswerModel).values(
#                 [
#                     {
#                         TestAttemptAnswerModel.attempt_id: attempt_id,
#                         TestAttemptAnswerModel.question_id: question_id,
#                         TestAttemptAnswerModel.option_id: option_id,
#                     }
#                     for question_id, option_id in answers.items()
#                 ]
#             )
#         )
#         await session.execute(
#             sa.update(TestAttemptModel)
#             .where(TestAttemptModel.id == attempt_id)
#             .values(
#                 {
#                     TestAttemptModel.status: domain.TestAttemptStatus.SUBMITTED,
#                     TestAttemptModel.submitted_at: at,
#                     TestAttemptModel.correct_count: correct_count,
#                 }
#             )
#         )

#     async def add_pdf_import(
#         self,
#         session: AsyncSession,
#         *,
#         import_id: domain.PdfImportId,
#         source_id: domain.QuestionSourceId,
#         object_key: str,
#         filename: str,
#         size_bytes: int,
#         sha256: str,
#         parser_version: str,
#         created_by: domain.UserId,
#         at: datetime,
#     ) -> None:
#         await session.execute(
#             sa.insert(PdfImportModel).values(
#                 {
#                     PdfImportModel.id: import_id,
#                     PdfImportModel.source_id: source_id,
#                     PdfImportModel.object_key: object_key,
#                     PdfImportModel.original_filename: filename,
#                     PdfImportModel.size_bytes: size_bytes,
#                     PdfImportModel.sha256: sha256,
#                     PdfImportModel.parser_version: parser_version,
#                     PdfImportModel.status: domain.PdfImportStatus.REQUESTED,
#                     PdfImportModel.source_status: domain.PdfSourceStatus.STORED,
#                     PdfImportModel.request_version: 1,
#                     PdfImportModel.attempt_count: 0,
#                     PdfImportModel.last_error_code: None,
#                     PdfImportModel.retryable: False,
#                     PdfImportModel.created_by: created_by,
#                     PdfImportModel.created_at: at,
#                     PdfImportModel.updated_at: at,
#                     PdfImportModel.deleted_at: None,
#                 }
#             )
#         )

#     async def get_pdf_import(
#         self,
#         session: AsyncSession,
#         import_id: domain.PdfImportId,
#         *,
#         lock: bool = False,
#     ) -> PdfImportModel | None:
#         statement = sa.select(PdfImportModel).where(PdfImportModel.id == import_id)
#         if lock:
#             statement = statement.with_for_update()
#         return cast(PdfImportModel | None, await session.scalar(statement))

#     async def update_pdf_import(
#         self,
#         session: AsyncSession,
#         import_id: domain.PdfImportId,
#         values: Mapping[sa.orm.InstrumentedAttribute[object], object],
#     ) -> None:
#         await session.execute(
#             sa.update(PdfImportModel)
#             .where(PdfImportModel.id == import_id)
#             .values(values)
#         )

#     async def batch_for_import(
#         self, session: AsyncSession, import_id: domain.PdfImportId
#     ) -> QuestionBatchModel | None:
#         return cast(
#             QuestionBatchModel | None,
#             await session.scalar(
#                 sa.select(QuestionBatchModel).where(
#                     QuestionBatchModel.import_id == import_id
#                 )
#             ),
#         )

#     async def _course(self, session: AsyncSession, model: CourseModel) -> domain.Course:
#         unit_models = (
#             await session.scalars(
#                 sa.select(CourseUnitModel)
#                 .where(CourseUnitModel.course_id == model.id)
#                 .order_by(CourseUnitModel.position)
#             )
#         ).all()
#         unit_ids = [item.id for item in unit_models]
#         mission_models = (
#             (
#                 await session.scalars(
#                     sa.select(CourseMissionModel)
#                     .where(CourseMissionModel.unit_id.in_(unit_ids))
#                     .order_by(CourseMissionModel.unit_id, CourseMissionModel.position)
#                 )
#             ).all()
#             if unit_ids
#             else []
#         )
#         missions_by_unit: dict[domain.UnitId, list[domain.Mission]] = {}
#         for item in mission_models:
#             configuration = cast(dict[str, domain.JsonValue], item.configuration)
#             missions_by_unit.setdefault(domain.UnitId(item.unit_id), []).append(
#                 domain.Mission(
#                     mission_id=domain.MissionId(item.id),
#                     title=item.title,
#                     description=item.description,
#                     order=item.position,
#                     type_key=item.type_key,
#                     early_access=item.early_access,
#                     configuration_version=item.configuration_version,
#                     configuration=configuration,
#                 )
#             )
#         units = tuple(
#             domain.Unit(
#                 unit_id=domain.UnitId(item.id),
#                 title=item.title,
#                 description=item.description,
#                 order=item.position,
#                 early_access=item.early_access,
#                 missions=tuple(missions_by_unit.get(domain.UnitId(item.id), [])),
#             )
#             for item in unit_models
#         )
#         return domain.Course.rehydrate(
#             course_id=domain.CourseId(model.id),
#             title=model.title,
#             description=model.description,
#             status=model.status,
#             created_by=domain.UserId(model.created_by),
#             created_at=model.created_at,
#             published_at=model.published_at,
#             archived_at=model.archived_at,
#             units=units,
#         )

#     async def _batch(
#         self, session: AsyncSession, model: QuestionBatchModel
#     ) -> domain.QuestionBatch:
#         question_models = (
#             await session.scalars(
#                 sa.select(QuestionModel)
#                 .where(QuestionModel.batch_id == model.id)
#                 .order_by(QuestionModel.id)
#             )
#         ).all()
#         question_ids = [item.id for item in question_models]
#         option_models = (
#             (
#                 await session.scalars(
#                     sa.select(QuestionOptionModel)
#                     .where(QuestionOptionModel.question_id.in_(question_ids))
#                     .order_by(
#                         QuestionOptionModel.question_id, QuestionOptionModel.position
#                     )
#                 )
#             ).all()
#             if question_ids
#             else []
#         )
#         options_by_question: dict[domain.QuestionId, list[domain.QuestionOption]] = {}
#         for item in option_models:
#             options_by_question.setdefault(
#                 domain.QuestionId(item.question_id), []
#             ).append(
#                 domain.QuestionOption(
#                     option_id=domain.OptionId(item.id),
#                     text=item.text,
#                     order=item.position,
#                     is_correct=item.is_correct,
#                 )
#             )
#         return domain.QuestionBatch.rehydrate(
#             batch_id=domain.QuestionBatchId(model.id),
#             source_id=domain.QuestionSourceId(model.source_id),
#             import_id=domain.PdfImportId(model.import_id) if model.import_id else None,
#             status=model.status,
#             created_by=domain.UserId(model.created_by),
#             created_at=model.created_at,
#             published_at=model.published_at,
#             questions=tuple(
#                 domain.Question(
#                     question_id=domain.QuestionId(item.id),
#                     prompt=item.prompt,
#                     difficulty=item.difficulty,
#                     page_number=item.page_number,
#                     options=tuple(
#                         options_by_question.get(domain.QuestionId(item.id), [])
#                     ),
#                 )
#                 for item in question_models
#             ),
#         )
