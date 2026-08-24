# import asyncio
# from collections.abc import Mapping
# from contextlib import suppress
# from datetime import UTC, datetime
# from pathlib import Path
# from tempfile import TemporaryDirectory
# from typing import BinaryIO

# from sqlalchemy.exc import IntegrityError
# from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
# from uuid6 import uuid7

# from src.modules.events import OutboxWriter
# from src.shared.const import DBLock, DomainEvent

# from .. import domain
# from ..infra import CourseRepository
# from ..infra.db_models import PdfImportModel
# from ..infra.pdf_parser import (
#     ParsedQuestion,
#     PdfContentError,
#     PdfParserRegistry,
#     UnsupportedPdfParser,
# )
# from ..infra.storage import S3PdfStorage
# from . import errors
# from .models import (
#     ActorContext,
#     AnswerFeedback,
#     MissionDraft,
#     PdfImportView,
#     QuestionDraft,
#     TestAttemptView,
#     TestSubmissionResult,
#     UnitDraft,
# )


# def _now() -> datetime:
#     return datetime.now(UTC)


# class CourseAdminService:
#     def __init__(
#         self,
#         *,
#         repo: CourseRepository,
#         session_maker: async_sessionmaker[AsyncSession],
#         outbox_writer: OutboxWriter,
#     ) -> None:
#         self._repo = repo
#         self._session_maker = session_maker
#         self._outbox_writer = outbox_writer

#     async def create_course(
#         self, actor: ActorContext, *, title: str, description: str | None
#     ) -> domain.CourseId:
#         self._require_admin(actor)
#         course = domain.Course(
#             course_id=domain.CourseId(uuid7()),
#             title=title,
#             description=description,
#             created_by=actor.user_id,
#             created_at=_now(),
#         )
#         async with self._session_maker.begin() as session:
#             await self._repo.add(session, course)
#         return course.course_id

#     async def replace_curriculum(
#         self,
#         actor: ActorContext,
#         *,
#         course_id: domain.CourseId,
#         title: str,
#         description: str | None,
#         units: tuple[UnitDraft, ...],
#     ) -> None:
#         self._require_admin(actor)
#         supplied_unit_ids = [item.unit_id for item in units if item.unit_id is not None]
#         supplied_mission_ids = [
#             mission.mission_id
#             for unit in units
#             for mission in unit.missions
#             if mission.mission_id is not None
#         ]
#         if len(set(supplied_unit_ids)) != len(supplied_unit_ids):
#             raise domain.InvalidCourse("unit identifiers must be unique")
#         if len(set(supplied_mission_ids)) != len(supplied_mission_ids):
#             raise domain.InvalidCourse("mission identifiers must be unique")
#         async with self._session_maker.begin() as session:
#             course = await self._required_course(session, course_id, lock=True)
#             existing_unit_ids = {unit.unit_id for unit in course.units}
#             existing_mission_ids = {
#                 mission.mission_id for unit in course.units for mission in unit.missions
#             }
#             built_units: list[domain.Unit] = []
#             assignments: dict[domain.MissionId, tuple[domain.QuestionId, ...]] = {}
#             for unit_order, unit in enumerate(units, start=1):
#                 if unit.unit_id is not None and unit.unit_id not in existing_unit_ids:
#                     raise domain.InvalidCourse("unit does not belong to this course")
#                 unit_id = unit.unit_id or domain.UnitId(uuid7())
#                 built_missions: list[domain.Mission] = []
#                 for mission_order, mission in enumerate(unit.missions, start=1):
#                     if (
#                         mission.mission_id is not None
#                         and mission.mission_id not in existing_mission_ids
#                     ):
#                         raise domain.InvalidCourse(
#                             "mission does not belong to this course"
#                         )
#                     mission_id = mission.mission_id or domain.MissionId(uuid7())
#                     built = self._mission(mission_id, mission_order, mission)
#                     domain.validate_mission_configuration(built)
#                     if built.type_key == "test":
#                         if not mission.question_ids:
#                             raise errors.InvalidQuestionSelection(
#                                 "test mission requires at least one question"
#                             )
#                         if len(set(mission.question_ids)) != len(mission.question_ids):
#                             raise errors.InvalidQuestionSelection(
#                                 "question selection contains duplicates"
#                             )
#                         published = await self._repo.published_question_ids(
#                             session, mission.question_ids
#                         )
#                         if published != frozenset(mission.question_ids):
#                             raise errors.InvalidQuestionSelection(
#                                 "all selected questions must be published"
#                             )
#                         assignments[mission_id] = mission.question_ids
#                     elif mission.question_ids:
#                         raise errors.InvalidQuestionSelection(
#                             "only test missions accept questions"
#                         )
#                     built_missions.append(built)
#                 built_units.append(
#                     domain.Unit(
#                         unit_id=unit_id,
#                         title=unit.title,
#                         description=unit.description,
#                         order=unit_order,
#                         early_access=unit.early_access,
#                         missions=tuple(built_missions),
#                     )
#                 )
#             course.replace_draft(
#                 title=title, description=description, units=tuple(built_units)
#             )
#             await self._repo.update(session, course)
#             await self._repo.replace_curriculum(session, course)
#             for mission_id, question_ids in assignments.items():
#                 await self._repo.assign_questions(
#                     session, mission_id=mission_id, question_ids=question_ids
#                 )

#     async def publish_course(
#         self, actor: ActorContext, course_id: domain.CourseId
#     ) -> None:
#         self._require_admin(actor)
#         async with self._session_maker.begin() as session:
#             course = await self._required_course(session, course_id, lock=True)
#             mission_ids = [
#                 mission.mission_id
#                 for unit in course.units
#                 for mission in unit.missions
#                 if mission.type_key == "test"
#             ]
#             counts = await self._repo.test_question_counts(session, mission_ids)
#             course.publish(
#                 published_by=actor.user_id,
#                 at=_now(),
#                 test_question_counts=counts,
#             )
#             await self._repo.update(session, course)
#             await self._write(session, course.collect_events())

#     async def archive_course(
#         self, actor: ActorContext, course_id: domain.CourseId
#     ) -> None:
#         self._require_admin(actor)
#         async with self._session_maker.begin() as session:
#             course = await self._required_course(session, course_id, lock=True)
#             course.archive(archived_by=actor.user_id, at=_now())
#             await self._repo.update(session, course)
#             await self._write(session, course.collect_events())

#     async def create_source(
#         self,
#         actor: ActorContext,
#         *,
#         title: str,
#         edition: str | None,
#     ) -> domain.QuestionSourceId:
#         self._require_admin(actor)
#         normalized_title = domain.course.normalize_text(
#             title, field="question source title"
#         )
#         source_id = domain.QuestionSourceId(uuid7())
#         async with self._session_maker.begin() as session:
#             await self._repo.add_source(
#                 session,
#                 source_id=source_id,
#                 title=normalized_title,
#                 edition=edition.strip() if edition else None,
#                 created_by=actor.user_id,
#                 at=_now(),
#             )
#         return source_id

#     async def create_batch(
#         self, actor: ActorContext, source_id: domain.QuestionSourceId
#     ) -> domain.QuestionBatchId:
#         self._require_admin(actor)
#         batch = domain.QuestionBatch(
#             batch_id=domain.QuestionBatchId(uuid7()),
#             source_id=source_id,
#             import_id=None,
#             created_by=actor.user_id,
#             created_at=_now(),
#         )
#         async with self._session_maker.begin() as session:
#             if not await self._repo.source_exists(session, source_id):
#                 raise errors.QuestionSourceNotFound()
#             await self._repo.add_batch(session, batch)
#         return batch.batch_id

#     async def replace_questions(
#         self,
#         actor: ActorContext,
#         *,
#         batch_id: domain.QuestionBatchId,
#         questions: tuple[QuestionDraft, ...],
#     ) -> None:
#         self._require_admin(actor)
#         supplied_question_ids = [
#             item.question_id for item in questions if item.question_id is not None
#         ]
#         supplied_option_ids = [
#             option.option_id
#             for question in questions
#             for option in question.options
#             if option.option_id is not None
#         ]
#         if len(set(supplied_question_ids)) != len(supplied_question_ids):
#             raise domain.InvalidQuestion("question identifiers must be unique")
#         if len(set(supplied_option_ids)) != len(supplied_option_ids):
#             raise domain.InvalidQuestion("option identifiers must be unique")
#         async with self._session_maker.begin() as session:
#             batch = await self._required_batch(session, batch_id, lock=True)
#             existing_question_ids = {item.question_id for item in batch.questions}
#             existing_option_ids = {
#                 option.option_id for item in batch.questions for option in item.options
#             }
#             built_questions: list[domain.Question] = []
#             for question in questions:
#                 if (
#                     question.question_id is not None
#                     and question.question_id not in existing_question_ids
#                 ):
#                     raise domain.InvalidQuestion("question does not belong to batch")
#                 if len(question.options) != 4:
#                     raise domain.InvalidQuestion(
#                         "question requires exactly four options"
#                     )
#                 option_models: list[domain.QuestionOption] = []
#                 for order, option in enumerate(question.options, start=1):
#                     if (
#                         option.option_id is not None
#                         and option.option_id not in existing_option_ids
#                     ):
#                         raise domain.InvalidQuestion("option does not belong to batch")
#                     option_models.append(
#                         domain.QuestionOption(
#                             option_id=option.option_id or domain.OptionId(uuid7()),
#                             text=option.text,
#                             order=order,
#                             is_correct=option.is_correct,
#                         )
#                     )
#                 built_questions.append(
#                     domain.Question(
#                         question_id=question.question_id or domain.QuestionId(uuid7()),
#                         prompt=question.prompt,
#                         difficulty=question.difficulty,
#                         page_number=question.page_number,
#                         options=tuple(option_models),
#                     )
#                 )
#             batch.replace_questions(tuple(built_questions))
#             await self._repo.replace_questions(session, batch)

#     async def publish_batch(
#         self, actor: ActorContext, batch_id: domain.QuestionBatchId
#     ) -> None:
#         self._require_admin(actor)
#         async with self._session_maker.begin() as session:
#             batch = await self._required_batch(session, batch_id, lock=True)
#             batch.publish(at=_now())
#             await self._repo.update_batch(session, batch)
#             if batch.import_id is not None:
#                 await self._repo.update_pdf_import(
#                     session,
#                     batch.import_id,
#                     {
#                         PdfImportModel.source_status: domain.PdfSourceStatus.DELETION_PENDING,
#                         PdfImportModel.updated_at: _now(),
#                     },
#                 )
#             await self._write(session, batch.collect_events())

#     async def get_batch(
#         self, actor: ActorContext, batch_id: domain.QuestionBatchId
#     ) -> domain.QuestionBatch:
#         self._require_admin(actor)
#         async with self._session_maker.begin() as session:
#             return await self._required_batch(session, batch_id, lock=False)

#     @staticmethod
#     def _mission(
#         mission_id: domain.MissionId, order: int, draft: MissionDraft
#     ) -> domain.Mission:
#         return domain.Mission(
#             mission_id=mission_id,
#             title=draft.title,
#             description=draft.description,
#             order=order,
#             type_key=draft.type_key.strip(),
#             early_access=draft.early_access,
#             configuration_version=draft.configuration_version,
#             configuration=draft.configuration,
#         )

#     async def _required_course(
#         self, session: AsyncSession, course_id: domain.CourseId, *, lock: bool
#     ) -> domain.Course:
#         course = await self._repo.get_by_id(
#             session, course_id, db_lock=DBLock(is_active=True) if lock else None
#         )
#         if course is None:
#             raise errors.CourseNotFound()
#         return course

#     async def _required_batch(
#         self, session: AsyncSession, batch_id: domain.QuestionBatchId, *, lock: bool
#     ) -> domain.QuestionBatch:
#         batch = await self._repo.get_batch(session, batch_id, lock=lock)
#         if batch is None:
#             raise errors.QuestionBatchNotFound()
#         return batch

#     async def _write(self, session: AsyncSession, events: list[DomainEvent]) -> None:
#         await self._outbox_writer.write(
#             session=session, events=events, schema_version=1
#         )

#     @staticmethod
#     def _require_admin(actor: ActorContext) -> None:
#         if not actor.is_platform_admin:
#             raise errors.CourseAccessDenied("platform administrator required")


# class CourseLearnerService:
#     def __init__(
#         self,
#         *,
#         repo: CourseRepository,
#         session_maker: async_sessionmaker[AsyncSession],
#         outbox_writer: OutboxWriter,
#     ) -> None:
#         self._repo = repo
#         self._session_maker = session_maker
#         self._outbox_writer = outbox_writer

#     async def enroll(self, actor: ActorContext, course_id: domain.CourseId) -> None:
#         at = _now()
#         async with self._session_maker.begin() as session:
#             course = await self._required_course(session, course_id)
#             if course.status is not domain.CourseStatus.PUBLISHED:
#                 raise errors.CourseAccessDenied("course is not accepting enrollment")
#             await self._repo.ensure_progress(
#                 session, course_id=course_id, user_id=actor.user_id, at=at
#             )
#             progress = await self._repo.get_progress(
#                 session, course_id=course_id, user_id=actor.user_id, lock=True
#             )
#             if progress is None:
#                 raise RuntimeError("learner progress was not created")
#             events: list[DomainEvent] = []
#             if await self._repo.enroll(
#                 session, course_id=course_id, user_id=actor.user_id, at=at
#             ):
#                 events.append(
#                     domain.UserEnrolledInCourse(
#                         course_id=course_id, user_id=actor.user_id, occurred_at=at
#                     )
#                 )
#             _, completed_missions = await self._repo.completed_ids(
#                 session, course=course, user_id=actor.user_id
#             )
#             if len(completed_missions) == sum(
#                 len(unit.missions) for unit in course.units
#             ) and await self._repo.complete_course(
#                 session, course_id=course_id, user_id=actor.user_id, at=at
#             ):
#                 events.append(
#                     domain.CourseCompleted(
#                         course_id=course_id,
#                         user_id=actor.user_id,
#                         occurred_at=at,
#                     )
#                 )
#             await self._write(session, events)

#     async def acknowledge_memorization(
#         self, actor: ActorContext, mission_id: domain.MissionId
#     ) -> None:
#         async with self._session_maker.begin() as session:
#             context = await self._required_mission(session, mission_id)
#             if context[2].type_key != "memorization":
#                 raise errors.WrongMissionType()
#             await self._assert_access_and_lock(session, actor, *context)
#             await self._complete_mission(session, actor.user_id, *context, at=_now())

#     async def start_test(
#         self, actor: ActorContext, mission_id: domain.MissionId
#     ) -> TestAttemptView:
#         at = _now()
#         try:
#             async with self._session_maker.begin() as session:
#                 context = await self._required_mission(session, mission_id)
#                 if context[2].type_key != "test":
#                     raise errors.WrongMissionType()
#                 await self._assert_access_and_lock(session, actor, *context)
#                 question_ids = await self._repo.mission_question_ids(
#                     session, mission_id
#                 )
#                 if not question_ids:
#                     raise errors.InvalidQuestionSelection("test has no questions")
#                 attempt_id = domain.TestAttemptId(uuid7())
#                 await self._repo.add_attempt(
#                     session,
#                     attempt_id=attempt_id,
#                     mission_id=mission_id,
#                     user_id=actor.user_id,
#                     question_ids=question_ids,
#                     at=at,
#                 )
#                 return await self._attempt_view(session, attempt_id)
#         except IntegrityError as error:
#             raise errors.TestAttemptConflict(
#                 "an open attempt already exists"
#             ) from error

#     async def get_attempt(
#         self, actor: ActorContext, attempt_id: domain.TestAttemptId
#     ) -> TestAttemptView:
#         async with self._session_maker.begin() as session:
#             model = await self._repo.get_attempt(session, attempt_id)
#             if model is None or (
#                 model.user_id != actor.user_id and not actor.is_platform_admin
#             ):
#                 raise errors.TestAttemptNotFound()
#             return await self._attempt_view(session, attempt_id)

#     async def submit_test(
#         self,
#         actor: ActorContext,
#         attempt_id: domain.TestAttemptId,
#         answers: Mapping[domain.QuestionId, domain.OptionId],
#     ) -> TestSubmissionResult:
#         at = _now()
#         async with self._session_maker.begin() as session:
#             attempt = await self._repo.get_attempt(session, attempt_id, lock=True)
#             if attempt is None or attempt.user_id != actor.user_id:
#                 raise errors.TestAttemptNotFound()
#             question_ids = await self._repo.attempt_question_ids(session, attempt_id)
#             if set(answers) != set(question_ids):
#                 raise errors.InvalidTestSubmission(
#                     "one answer is required for every attempt question"
#                 )
#             options = await self._repo.question_options(session, question_ids)
#             valid_by_question = {
#                 question_id: {option.option_id for option in options[question_id]}
#                 for question_id in question_ids
#             }
#             if any(
#                 option_id not in valid_by_question[question_id]
#                 for question_id, option_id in answers.items()
#             ):
#                 raise errors.InvalidTestSubmission(
#                     "selected option does not belong to question"
#                 )
#             existing = await self._repo.existing_answers(session, attempt_id)
#             if attempt.status is domain.TestAttemptStatus.SUBMITTED:
#                 if existing != dict(answers):
#                     raise errors.TestAttemptConflict()
#                 return self._submission_result(attempt_id, answers, options)
#             result = self._submission_result(attempt_id, answers, options)
#             await self._repo.submit_attempt(
#                 session,
#                 attempt_id=attempt_id,
#                 answers=answers,
#                 correct_count=result.correct_count,
#                 at=at,
#             )
#             context = await self._required_mission(
#                 session, domain.MissionId(attempt.mission_id)
#             )
#             await self._assert_access_and_lock(session, actor, *context)
#             await self._complete_mission(session, actor.user_id, *context, at=at)
#             return result

#     async def _assert_access_and_lock(
#         self,
#         session: AsyncSession,
#         actor: ActorContext,
#         course: domain.Course,
#         unit: domain.Unit,
#         mission: domain.Mission,
#     ) -> None:
#         at = _now()
#         await self._repo.ensure_progress(
#             session, course_id=course.course_id, user_id=actor.user_id, at=at
#         )
#         progress = await self._repo.get_progress(
#             session,
#             course_id=course.course_id,
#             user_id=actor.user_id,
#             lock=True,
#         )
#         if progress is None:
#             raise RuntimeError("learner progress was not created")
#         completed_units, completed_missions = await self._repo.completed_ids(
#             session, course=course, user_id=actor.user_id
#         )
#         if not domain.can_access_mission(
#             course=course,
#             unit=unit,
#             mission=mission,
#             enrolled=progress.enrolled_at is not None,
#             completed_unit_ids=completed_units,
#             completed_mission_ids=completed_missions,
#         ):
#             raise errors.MissionLocked()

#     async def _complete_mission(
#         self,
#         session: AsyncSession,
#         user_id: domain.UserId,
#         course: domain.Course,
#         unit: domain.Unit,
#         mission: domain.Mission,
#         *,
#         at: datetime,
#     ) -> None:
#         emitted: list[DomainEvent] = []
#         if await self._repo.record_mission_completion(
#             session, mission_id=mission.mission_id, user_id=user_id, at=at
#         ):
#             emitted.append(
#                 domain.CourseMissionCompleted(
#                     course_id=course.course_id,
#                     unit_id=unit.unit_id,
#                     mission_id=mission.mission_id,
#                     user_id=user_id,
#                     occurred_at=at,
#                 )
#             )
#         completed_units, completed_missions = await self._repo.completed_ids(
#             session, course=course, user_id=user_id
#         )
#         if all(
#             item.mission_id in completed_missions for item in unit.missions
#         ) and await self._repo.record_unit_completion(
#             session, unit_id=unit.unit_id, user_id=user_id, at=at
#         ):
#             emitted.append(
#                 domain.CourseUnitCompleted(
#                     course_id=course.course_id,
#                     unit_id=unit.unit_id,
#                     user_id=user_id,
#                     occurred_at=at,
#                 )
#             )
#             completed_units = completed_units | {unit.unit_id}
#         progress = await self._repo.get_progress(
#             session, course_id=course.course_id, user_id=user_id
#         )
#         if (
#             progress is not None
#             and progress.enrolled_at is not None
#             and all(item.unit_id in completed_units for item in course.units)
#             and await self._repo.complete_course(
#                 session, course_id=course.course_id, user_id=user_id, at=at
#             )
#         ):
#             emitted.append(
#                 domain.CourseCompleted(
#                     course_id=course.course_id, user_id=user_id, occurred_at=at
#                 )
#             )
#         await self._write(session, emitted)

#     async def _attempt_view(
#         self, session: AsyncSession, attempt_id: domain.TestAttemptId
#     ) -> TestAttemptView:
#         attempt = await self._repo.get_attempt(session, attempt_id)
#         if attempt is None:
#             raise errors.TestAttemptNotFound()
#         question_ids = await self._repo.attempt_question_ids(session, attempt_id)
#         questions = await self._repo.question_models(session, question_ids)
#         options = await self._repo.question_options(session, question_ids)
#         from .models import AttemptQuestionView, OptionView

#         return TestAttemptView(
#             attempt_id=attempt_id,
#             mission_id=domain.MissionId(attempt.mission_id),
#             status=attempt.status,
#             questions=tuple(
#                 AttemptQuestionView(
#                     question_id=question_id,
#                     prompt=questions[question_id].prompt,
#                     order=order,
#                     options=tuple(
#                         OptionView(
#                             option_id=option.option_id,
#                             text=option.text,
#                             order=option.order,
#                         )
#                         for option in options[question_id]
#                     ),
#                 )
#                 for order, question_id in enumerate(question_ids, start=1)
#             ),
#             submitted_at=attempt.submitted_at,
#         )

#     @staticmethod
#     def _submission_result(
#         attempt_id: domain.TestAttemptId,
#         answers: Mapping[domain.QuestionId, domain.OptionId],
#         options: Mapping[domain.QuestionId, tuple[domain.QuestionOption, ...]],
#     ) -> TestSubmissionResult:
#         feedback: list[AnswerFeedback] = []
#         for question_id, selected in answers.items():
#             typed_options = options[question_id]
#             correct = next(
#                 option.option_id for option in typed_options if option.is_correct
#             )
#             feedback.append(
#                 AnswerFeedback(
#                     question_id=question_id,
#                     selected_option_id=selected,
#                     correct_option_id=correct,
#                     correct=selected == correct,
#                 )
#             )
#         return TestSubmissionResult(
#             attempt_id=attempt_id,
#             correct_count=sum(item.correct for item in feedback),
#             total_count=len(feedback),
#             feedback=tuple(feedback),
#         )

#     async def _required_course(
#         self, session: AsyncSession, course_id: domain.CourseId
#     ) -> domain.Course:
#         course = await self._repo.get_by_id(session, course_id)
#         if course is None:
#             raise errors.CourseNotFound()
#         return course

#     async def _required_mission(
#         self, session: AsyncSession, mission_id: domain.MissionId
#     ) -> tuple[domain.Course, domain.Unit, domain.Mission]:
#         context = await self._repo.mission_context(session, mission_id)
#         if context is None:
#             raise errors.MissionNotFound()
#         return context

#     async def _write(self, session: AsyncSession, events: list[DomainEvent]) -> None:
#         await self._outbox_writer.write(
#             session=session, events=events, schema_version=1
#         )


# class PdfImportService:
#     def __init__(
#         self,
#         *,
#         repo: CourseRepository,
#         storage: S3PdfStorage,
#         parsers: PdfParserRegistry,
#         session_maker: async_sessionmaker[AsyncSession],
#         outbox_writer: OutboxWriter,
#     ) -> None:
#         self._repo = repo
#         self._storage = storage
#         self._parsers = parsers
#         self._session_maker = session_maker
#         self._outbox_writer = outbox_writer

#     async def upload(
#         self,
#         actor: ActorContext,
#         *,
#         source_id: domain.QuestionSourceId,
#         filename: str,
#         content_type: str | None,
#         parser_version: str,
#         stream: BinaryIO,
#     ) -> domain.PdfImportId:
#         CourseAdminService._require_admin(actor)
#         normalized_parser_version = parser_version.strip()
#         if not normalized_parser_version:
#             raise ValueError("PDF parser version is required")
#         import_id = domain.PdfImportId(uuid7())
#         object_key = f"course/pdf-imports/{import_id}.pdf"
#         stored = await self._storage.upload_pdf(
#             object_key=object_key,
#             filename=filename,
#             content_type=content_type,
#             stream=stream,
#         )
#         at = _now()
#         try:
#             async with self._session_maker.begin() as session:
#                 if not await self._repo.source_exists(session, source_id):
#                     raise errors.QuestionSourceNotFound()
#                 await self._repo.add_pdf_import(
#                     session,
#                     import_id=import_id,
#                     source_id=source_id,
#                     object_key=object_key,
#                     filename=filename,
#                     size_bytes=stored.size_bytes,
#                     sha256=stored.sha256,
#                     parser_version=normalized_parser_version,
#                     created_by=actor.user_id,
#                     at=at,
#                 )
#                 await self._outbox_writer.write(
#                     session=session,
#                     events=[
#                         domain.CoursePdfImportRequested(
#                             import_id=import_id,
#                             request_version=1,
#                             occurred_at=at,
#                         )
#                     ],
#                     schema_version=1,
#                 )
#         except Exception:
#             with suppress(Exception):
#                 await self._storage.delete(object_key)
#             raise
#         return import_id

#     async def retry(self, actor: ActorContext, import_id: domain.PdfImportId) -> None:
#         CourseAdminService._require_admin(actor)
#         at = _now()
#         async with self._session_maker.begin() as session:
#             item = await self._repo.get_pdf_import(session, import_id, lock=True)
#             if item is None:
#                 raise errors.PdfImportNotFound()
#             if (
#                 item.status is not domain.PdfImportStatus.FAILED
#                 or item.source_status is domain.PdfSourceStatus.DELETED
#             ):
#                 raise errors.PdfImportNotRetryable()
#             version = item.request_version + 1
#             await self._repo.update_pdf_import(
#                 session,
#                 import_id,
#                 {
#                     PdfImportModel.status: domain.PdfImportStatus.REQUESTED,
#                     PdfImportModel.request_version: version,
#                     PdfImportModel.last_error_code: None,
#                     PdfImportModel.retryable: False,
#                     PdfImportModel.updated_at: at,
#                 },
#             )
#             await self._outbox_writer.write(
#                 session=session,
#                 events=[
#                     domain.CoursePdfImportRequested(
#                         import_id=import_id,
#                         request_version=version,
#                         occurred_at=at,
#                     )
#                 ],
#                 schema_version=1,
#             )

#     async def process(self, event: domain.CoursePdfImportRequested) -> None:
#         at = _now()
#         async with self._session_maker.begin() as session:
#             item = await self._repo.get_pdf_import(session, event.import_id, lock=True)
#             if item is None or item.request_version != event.request_version:
#                 return
#             if item.status is domain.PdfImportStatus.REVIEW:
#                 return
#             attempt = item.attempt_count + 1
#             try:
#                 parser = self._parsers.parser(item.parser_version)
#             except UnsupportedPdfParser:
#                 await self._fail_import(
#                     session,
#                     event,
#                     attempt=attempt,
#                     reason="unsupported_parser",
#                     retryable=False,
#                     at=at,
#                 )
#                 return
#             await self._repo.update_pdf_import(
#                 session,
#                 event.import_id,
#                 {
#                     PdfImportModel.status: domain.PdfImportStatus.PROCESSING,
#                     PdfImportModel.attempt_count: attempt,
#                     PdfImportModel.last_error_code: None,
#                     PdfImportModel.retryable: False,
#                     PdfImportModel.updated_at: at,
#                 },
#             )
#             object_key = item.object_key
#             source_id = domain.QuestionSourceId(item.source_id)
#             created_by = domain.UserId(item.created_by)

#         try:
#             with TemporaryDirectory(prefix="course-pdf-") as directory:
#                 path = Path(directory) / "source.pdf"
#                 await self._storage.download(object_key, str(path))
#                 parsed_questions = await asyncio.to_thread(parser, str(path))
#             batch = self._parsed_batch(
#                 event=event,
#                 source_id=source_id,
#                 created_by=created_by,
#                 parsed_questions=parsed_questions,
#                 at=at,
#             )
#         except (PdfContentError, domain.InvalidQuestion, ValueError):
#             await self._record_failure(
#                 event,
#                 attempt=attempt,
#                 reason="invalid_pdf_content",
#                 retryable=False,
#             )
#             return
#         except Exception:
#             await self._record_failure(
#                 event,
#                 attempt=attempt,
#                 reason="pdf_import_infrastructure",
#                 retryable=True,
#             )
#             raise

#         completed_at = _now()
#         async with self._session_maker.begin() as session:
#             current = await self._repo.get_pdf_import(
#                 session, event.import_id, lock=True
#             )
#             if current is None or current.request_version != event.request_version:
#                 return
#             if current.status is domain.PdfImportStatus.REVIEW:
#                 return
#             await self._repo.add_batch(session, batch)
#             await self._repo.replace_questions(session, batch)
#             await self._repo.update_pdf_import(
#                 session,
#                 event.import_id,
#                 {
#                     PdfImportModel.status: domain.PdfImportStatus.REVIEW,
#                     PdfImportModel.last_error_code: None,
#                     PdfImportModel.retryable: False,
#                     PdfImportModel.updated_at: completed_at,
#                 },
#             )
#             await self._outbox_writer.write(
#                 session=session,
#                 events=[
#                     domain.CoursePdfImportSucceeded(
#                         import_id=event.import_id,
#                         batch_id=batch.batch_id,
#                         request_version=event.request_version,
#                         occurred_at=completed_at,
#                     )
#                 ],
#                 schema_version=1,
#             )

#     async def delete_source(self, event: domain.QuestionBatchPublished) -> None:
#         if event.import_id is None:
#             return
#         async with self._session_maker.begin() as session:
#             item = await self._repo.get_pdf_import(session, event.import_id)
#             if item is None or item.source_status is domain.PdfSourceStatus.DELETED:
#                 return
#             object_key = item.object_key
#         await self._storage.delete(object_key)
#         at = _now()
#         async with self._session_maker.begin() as session:
#             item = await self._repo.get_pdf_import(session, event.import_id, lock=True)
#             if item is None or item.source_status is domain.PdfSourceStatus.DELETED:
#                 return
#             await self._repo.update_pdf_import(
#                 session,
#                 event.import_id,
#                 {
#                     PdfImportModel.source_status: domain.PdfSourceStatus.DELETED,
#                     PdfImportModel.deleted_at: at,
#                     PdfImportModel.updated_at: at,
#                 },
#             )
#             await self._outbox_writer.write(
#                 session=session,
#                 events=[
#                     domain.CoursePdfSourceDeleted(
#                         import_id=event.import_id, occurred_at=at
#                     )
#                 ],
#                 schema_version=1,
#             )

#     async def get(
#         self, actor: ActorContext, import_id: domain.PdfImportId
#     ) -> PdfImportView:
#         CourseAdminService._require_admin(actor)
#         async with self._session_maker.begin() as session:
#             item = await self._repo.get_pdf_import(session, import_id)
#             if item is None:
#                 raise errors.PdfImportNotFound()
#             batch = await self._repo.batch_for_import(session, import_id)
#             return PdfImportView(
#                 import_id=domain.PdfImportId(item.id),
#                 source_id=domain.QuestionSourceId(item.source_id),
#                 filename=item.original_filename,
#                 parser_version=item.parser_version,
#                 status=item.status,
#                 source_status=item.source_status,
#                 request_version=item.request_version,
#                 attempt_count=item.attempt_count,
#                 last_error_code=item.last_error_code,
#                 retryable=item.retryable,
#                 batch_id=domain.QuestionBatchId(batch.id) if batch else None,
#                 created_at=item.created_at,
#                 updated_at=item.updated_at,
#             )

#     async def _fail_import(
#         self,
#         session: AsyncSession,
#         event: domain.CoursePdfImportRequested,
#         *,
#         attempt: int,
#         reason: str,
#         retryable: bool,
#         at: datetime,
#     ) -> None:
#         await self._repo.update_pdf_import(
#             session,
#             event.import_id,
#             {
#                 PdfImportModel.status: domain.PdfImportStatus.FAILED,
#                 PdfImportModel.attempt_count: attempt,
#                 PdfImportModel.last_error_code: reason,
#                 PdfImportModel.retryable: retryable,
#                 PdfImportModel.updated_at: at,
#             },
#         )
#         await self._outbox_writer.write(
#             session=session,
#             events=[
#                 domain.CoursePdfImportFailed(
#                     import_id=event.import_id,
#                     request_version=event.request_version,
#                     attempt=attempt,
#                     reason_code=reason,
#                     retryable=retryable,
#                     occurred_at=at,
#                 )
#             ],
#             schema_version=1,
#         )

#     async def _record_failure(
#         self,
#         event: domain.CoursePdfImportRequested,
#         *,
#         attempt: int,
#         reason: str,
#         retryable: bool,
#     ) -> None:
#         async with self._session_maker.begin() as session:
#             item = await self._repo.get_pdf_import(session, event.import_id, lock=True)
#             if item is None or item.request_version != event.request_version:
#                 return
#             await self._fail_import(
#                 session,
#                 event,
#                 attempt=attempt,
#                 reason=reason,
#                 retryable=retryable,
#                 at=_now(),
#             )

#     @staticmethod
#     def _parsed_batch(
#         *,
#         event: domain.CoursePdfImportRequested,
#         source_id: domain.QuestionSourceId,
#         created_by: domain.UserId,
#         parsed_questions: tuple[ParsedQuestion, ...],
#         at: datetime,
#     ) -> domain.QuestionBatch:
#         if not parsed_questions:
#             raise PdfContentError("PDF parser returned no questions")
#         batch = domain.QuestionBatch(
#             batch_id=domain.QuestionBatchId(uuid7()),
#             source_id=source_id,
#             import_id=event.import_id,
#             created_by=created_by,
#             created_at=at,
#         )
#         questions = tuple(
#             domain.Question(
#                 question_id=domain.QuestionId(uuid7()),
#                 prompt=item.prompt,
#                 difficulty=item.difficulty,
#                 page_number=item.page_number,
#                 options=tuple(
#                     domain.QuestionOption(
#                         option_id=domain.OptionId(uuid7()),
#                         text=option.text,
#                         order=position,
#                         is_correct=option.is_correct,
#                     )
#                     for position, option in enumerate(item.options, start=1)
#                 ),
#             )
#             for item in parsed_questions
#         )
#         batch.replace_questions(questions)
#         return batch
