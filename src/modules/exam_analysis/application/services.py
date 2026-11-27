from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.events import OutboxWriter
from src.modules.identity.application import StudentCurriculumLookup
from src.modules.learning_directory.application import CurriculumLookup

from .. import domain
from ..infra import ExamAnalysisRepo
from . import errors
from .models import (
    ActivateExamSeasonCommand,
    ActorContext,
    CompleteExamAnalysisCommand,
    CreateExamAnalysisCommand,
    CreateExamSeasonCommand,
    CreateScheduledExamCommand,
    DeleteExamAnalysisDraftCommand,
    DeleteExamSeasonCommand,
    DeleteScheduledExamCommand,
    DeleteSubjectResultCommand,
    ExamAnalysisDetailView,
    ExamSeasonView,
    ScheduledExamDetailView,
    ScheduledExamSubjectInput,
    UpdateScheduledExamCommand,
    UpsertQuestionAnalysesCommand,
    UpsertSubjectResultCommand,
    to_exam_analysis_detail_view,
    to_exam_season_view,
    to_scheduled_exam_detail_view,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _build_scheduled_exam_subjects(
    scheduled_exam_id: domain.ScheduledExamId,
    subject_inputs: tuple[ScheduledExamSubjectInput, ...],
) -> tuple[domain.ScheduledExamSubject, ...]:
    built: list[domain.ScheduledExamSubject] = []
    for item in subject_inputs:
        scheduled_subject_id = domain.ScheduledExamSubjectId(uuid7())
        sections = tuple(
            domain.ScheduledExamSubjectSection(
                id=domain.ScheduledExamSubjectSectionId(uuid7()),
                scheduled_exam_subject_id=scheduled_subject_id,
                section_id=section_id,
            )
            for section_id in item.section_ids
        )
        built.append(
            domain.ScheduledExamSubject(
                id=scheduled_subject_id,
                scheduled_exam_id=scheduled_exam_id,
                subject_id=item.subject_id,
                total_questions=item.total_questions,
                display_order=item.display_order,
                sections=sections,
            )
        )

    return tuple(built)


class ExamAnalysisService:
    def __init__(
        self,
        *,
        session_maker: async_sessionmaker[AsyncSession],
        repo: ExamAnalysisRepo,
        outbox_writer: OutboxWriter,
        curriculum_lookup: CurriculumLookup,
        student_curriculum_lookup: StudentCurriculumLookup,
    ) -> None:
        self._session_maker = session_maker
        self._repo = repo
        self._outbox_writer = outbox_writer
        self._curriculum_lookup = curriculum_lookup
        self._student_curriculum_lookup = student_curriculum_lookup

    # ============================== Admin Exam Seasons ==============================

    async def create_exam_season(
        self,
        actor: ActorContext,
        command: CreateExamSeasonCommand,
    ) -> ExamSeasonView:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        now = _now()
        season = domain.ExamSeason.create(
            id=domain.ExamSeasonId(uuid7()),
            kind=command.kind,
            jalali_year=command.jalali_year,
            is_active=command.is_active,
            at=now,
        )
        async with self._session_maker.begin() as session:
            await self._repo.add_exam_season(session, season)

        return to_exam_season_view(season)

    async def activate_exam_season(
        self,
        actor: ActorContext,
        command: ActivateExamSeasonCommand,
    ) -> ExamSeasonView:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        now = _now()
        async with self._session_maker.begin() as session:
            season = await self._repo.activate_exam_season(
                session, command.exam_season_id, at=now
            )
            if season is None:
                raise errors.ExamSeasonNotFound(
                    f"exam season {command.exam_season_id} not found"
                )

        return to_exam_season_view(season)

    async def delete_exam_season(
        self,
        actor: ActorContext,
        command: DeleteExamSeasonCommand,
    ) -> None:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        async with self._session_maker.begin() as session:
            season = await self._repo.get_exam_season_by_id(
                session, command.exam_season_id
            )
            if season is None:
                raise errors.ExamSeasonNotFound(
                    f"exam season {command.exam_season_id} not found"
                )

            season.assert_deletable()
            deleted = await self._repo.delete_exam_season(
                session, command.exam_season_id
            )
            if not deleted:
                raise errors.ExamSeasonNotFound(
                    f"exam season {command.exam_season_id} not found"
                )

    # ============================== Admin Scheduled Exams ==============================

    async def create_scheduled_exam(
        self,
        actor: ActorContext,
        command: CreateScheduledExamCommand,
    ) -> ScheduledExamDetailView:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        now = _now()
        scheduled_exam_id = domain.ScheduledExamId(uuid7())
        subjects = _build_scheduled_exam_subjects(scheduled_exam_id, command.subjects)
        scheduled_exam = domain.ScheduledExam.create(
            id=scheduled_exam_id,
            provider=command.provider,
            curriculum_id=command.curriculum_id,
            exam_season_id=command.exam_season_id,
            exam_date=command.exam_date,
            subjects=subjects,
            at=now,
        )

        if not await self._curriculum_lookup.is_selectable(command.curriculum_id):
            raise errors.ExamAnalysisCatalogItemNotFound(
                f"learning directory curriculum {command.curriculum_id} is unavailable"
            )

        subject_sections: dict[UUID, frozenset[UUID]] = {
            subject.subject_id: frozenset(sec.section_id for sec in subject.sections)
            for subject in scheduled_exam.subjects
        }
        async with self._session_maker.begin() as session:
            season = await self._repo.get_exam_season_by_id(
                session, command.exam_season_id
            )
            if season is None:
                raise errors.ExamSeasonNotFound(
                    f"exam season {command.exam_season_id} not found"
                )

            if not await self._curriculum_lookup.validate_subject_sections(
                session,
                command.curriculum_id,
                subject_sections=subject_sections,
            ):
                raise errors.ExamAnalysisCatalogItemNotFound(
                    "one or more subjects or sections are invalid for the selected curriculum"
                )

            await self._repo.add_scheduled_exam(session, scheduled_exam)

        return to_scheduled_exam_detail_view(scheduled_exam, season)

    async def update_scheduled_exam(
        self,
        actor: ActorContext,
        command: UpdateScheduledExamCommand,
    ) -> ScheduledExamDetailView:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        if not await self._curriculum_lookup.is_selectable(command.curriculum_id):
            raise errors.ExamAnalysisCatalogItemNotFound(
                f"learning directory curriculum {command.curriculum_id} is unavailable"
            )

        async with self._session_maker.begin() as session:
            now = _now()
            existing = await self._repo.get_scheduled_exam_by_id(
                session, command.scheduled_exam_id
            )
            if existing is None:
                raise errors.ScheduledExamNotFound(
                    f"scheduled exam {command.scheduled_exam_id} not found"
                )

            today = domain.tehran_today(now)
            existing.assert_mutable(today=today)

            if await self._repo.has_analyses_for_scheduled_exam(session, existing.id):
                raise domain.ScheduledExamInUse()

            season = await self._repo.get_exam_season_by_id(
                session, command.exam_season_id
            )
            if season is None:
                raise errors.ExamSeasonNotFound(
                    f"exam season {command.exam_season_id} not found"
                )

            new_subjects = _build_scheduled_exam_subjects(existing.id, command.subjects)
            existing.update(
                provider=command.provider,
                curriculum_id=command.curriculum_id,
                exam_season_id=command.exam_season_id,
                exam_date=command.exam_date,
                subjects=new_subjects,
                today=today,
                at=now,
            )

            subject_sections: dict[UUID, frozenset[UUID]] = {
                subject.subject_id: frozenset(
                    sec.section_id for sec in subject.sections
                )
                for subject in existing.subjects
            }
            if not await self._curriculum_lookup.validate_subject_sections(
                session,
                command.curriculum_id,
                subject_sections=subject_sections,
            ):
                raise errors.ExamAnalysisCatalogItemNotFound(
                    "one or more subjects or sections are invalid for the selected curriculum"
                )

            await self._repo.update_scheduled_exam(session, existing)

            return to_scheduled_exam_detail_view(existing, season)

    async def delete_scheduled_exam(
        self,
        actor: ActorContext,
        command: DeleteScheduledExamCommand,
    ) -> None:
        if not actor.is_platform_admin:
            raise errors.ExamAnalysisAccessDenied("administrator privileges required")

        async with self._session_maker.begin() as session:
            now = _now()
            existing = await self._repo.get_scheduled_exam_by_id(
                session, command.scheduled_exam_id
            )
            if existing is None:
                raise errors.ScheduledExamNotFound(
                    f"scheduled exam {command.scheduled_exam_id} not found"
                )

            existing.assert_mutable(today=domain.tehran_today(now))
            deleted = await self._repo.delete_scheduled_exam(
                session, command.scheduled_exam_id
            )
            if not deleted:
                raise errors.ScheduledExamNotFound(
                    f"scheduled exam {command.scheduled_exam_id} not found"
                )

    # ============================== Student Exam Analyses ==============================

    async def create_draft(
        self,
        actor: ActorContext,
        command: CreateExamAnalysisCommand,
    ) -> ExamAnalysisDetailView:
        if not actor.is_student:
            raise errors.ExamAnalysisAccessDenied(
                "only students can create exam analysis drafts"
            )

        async with self._session_maker.begin() as session:
            now = _now()
            curriculum_id = (
                await self._student_curriculum_lookup.get_active_student_curriculum_id(
                    session, actor.user_id
                )
            )
            if curriculum_id is None:
                raise errors.ExamAnalysisCatalogItemNotFound(
                    "student has no active curriculum"
                )

            record = await self._repo.get_scheduled_exam_with_season(
                session, command.scheduled_exam_id
            )
            if record is None:
                raise errors.ScheduledExamNotFound(
                    f"scheduled exam {command.scheduled_exam_id} not found"
                )

            scheduled_exam = record.scheduled_exam
            if scheduled_exam.curriculum_id != domain.CurriculumId(curriculum_id):
                raise domain.ScheduledExamCurriculumMismatch()

            analysis_id = domain.ExamAnalysisId(uuid7())
            analysis = domain.ExamAnalysis.create_draft(
                id=analysis_id,
                student_id=actor.user_id,
                scheduled_exam=scheduled_exam,
                season_is_active=record.season.is_active,
                at=now,
            )
            await self._repo.add(session, analysis)
            return to_exam_analysis_detail_view(analysis)

    async def delete_draft(
        self,
        actor: ActorContext,
        command: DeleteExamAnalysisDraftCommand,
    ) -> None:
        async with self._session_maker.begin() as session:
            analysis = await self._repo.get_for_deletion(
                session, command.exam_analysis_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            analysis.assert_can_delete()
            await self._repo.delete(session, analysis.id)

    async def upsert_subject_result(
        self,
        actor: ActorContext,
        command: UpsertSubjectResultCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analyses can be updated"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            scheduled_subject = await self._repo.get_scheduled_exam_subject(
                session, analysis.scheduled_exam_id, command.subject_id
            )
            if scheduled_subject is None:
                raise domain.SubjectNotInScheduledExam(
                    f"subject {command.subject_id} is not configured for scheduled exam {analysis.scheduled_exam_id}"
                )

            expected_version = analysis.version
            subject = analysis.upsert_subject(
                scheduled_subject=scheduled_subject,
                correct=command.correct,
                wrong=command.wrong,
                unanswered=command.unanswered,
                uncertain_correct=command.uncertain_correct,
                at=now,
            )

            await self._repo.save_subject_result(session, subject)
            await self._repo.update(
                session, analysis, expected_version=expected_version
            )
            refreshed_analysis = await self._repo.get_by_id(session, analysis.id)
            if refreshed_analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {analysis.id} not found"
                )
            return to_exam_analysis_detail_view(refreshed_analysis)

    async def delete_subject_result(
        self,
        actor: ActorContext,
        command: DeleteSubjectResultCommand,
    ) -> None:
        if not actor.is_student:
            raise errors.ExamAnalysisAccessDenied(
                "only students can delete exam analysis subjects"
            )

        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analysis subjects can be deleted"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            expected_version = analysis.version
            removed_subject = analysis.remove_subject(
                subject_id=command.subject_id,
                at=now,
            )
            if removed_subject is None:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            deleted = await self._repo.delete_subject_result(
                session,
                analysis_id=analysis.id,
                scheduled_exam_subject_id=removed_subject.scheduled_exam_subject_id,
            )
            if not deleted:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

    async def batch_upsert_question_analyses(
        self,
        actor: ActorContext,
        command: UpsertQuestionAnalysesCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_subject_mutation(
                session, command.exam_analysis_id, command.subject_id
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            if analysis.status is not domain.ExamAnalysisStatus.DRAFT:
                raise domain.ExamAnalysisCannotBeModified(
                    "only draft exam analyses can be updated"
                )

            if analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            subject = analysis.subjects.get(command.subject_id)
            if subject is None:
                raise errors.SubjectResultNotFound(
                    f"subject result {command.subject_id} not found in this exam analysis"
                )

            allowed_sections = await self._repo.get_scheduled_exam_subject_sections_map(
                session, subject.scheduled_exam_subject_id
            )
            incoming_questions = [
                domain.IncomingQuestionAnalysis(
                    question_number=q.question_number,
                    section_id=q.section_id,
                    response_status=q.response_status,
                    reason=q.reason,
                    solution_understanding=q.solution_understanding,
                )
                for q in command.questions
            ]

            expected_version = analysis.version
            saved_questions = analysis.upsert_questions(
                subject_id=command.subject_id,
                incoming_questions=incoming_questions,
                allowed_sections=allowed_sections,
                at=now,
            )

            await self._repo.save_question_analyses(session, saved_questions)
            await self._repo.update(
                session, analysis, expected_version=expected_version
            )
            refreshed_analysis = await self._repo.get_by_id(session, analysis.id)
            if refreshed_analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {analysis.id} not found"
                )
            return to_exam_analysis_detail_view(refreshed_analysis)

    async def complete(
        self,
        actor: ActorContext,
        command: CompleteExamAnalysisCommand,
    ) -> ExamAnalysisDetailView:
        async with self._session_maker.begin() as session:
            now = _now()
            analysis = await self._repo.get_for_completion(
                session,
                command.exam_analysis_id,
                owner_id=actor.user_id,
                expected_version=command.version,
            )
            if analysis is None:
                raise errors.ExamAnalysisNotFound(
                    f"exam analysis {command.exam_analysis_id} not found"
                )

            if analysis.student_id != actor.user_id:
                raise errors.ExamAnalysisAccessDenied("access denied to exam analysis")

            analysis.assert_can_complete()

            if command.version is not None and analysis.version != command.version:
                raise errors.ExamAnalysisVersionConflict(
                    f"version conflict: expected {command.version}, current {analysis.version}"
                )

            scheduled_exam = await self._repo.get_scheduled_exam_by_id(
                session, analysis.scheduled_exam_id
            )
            if scheduled_exam is None:
                raise errors.ScheduledExamNotFound(
                    f"scheduled exam {analysis.scheduled_exam_id} not found"
                )

            expected_version = analysis.version
            report_data = analysis.complete(scheduled_exam=scheduled_exam, at=now)

            await self._repo.save_report_projection(
                session,
                analysis_id=analysis.id,
                report_data=report_data,
                now=now,
            )

            await self._repo.update(
                session, analysis, expected_version=expected_version
            )

            events = analysis.collect_events()
            await self._outbox_writer.write(
                session=session, events=events, schema_version=1
            )

            return to_exam_analysis_detail_view(analysis)
