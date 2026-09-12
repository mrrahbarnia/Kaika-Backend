import secrets
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.learning_directory.application import CatalogItemLookup
from src.modules.study_planning.application import (
    LearningBlockReportResult,
    LearningBlockReportWriter,
    PlannedStudyBlockLookup,
)
from src.shared.const import DBLock

from .. import domain
from ..infra import StudyReflectionRepo, StudyRoomRepo, StudySessionRepo
from . import errors
from .models import (
    ActorContext,
    AdmissionResult,
    AdmissionStatus,
    AnswerSessionReflectionCommand,
    ChangeMemberRoleCommand,
    ChangeRoomMemberCommand,
    CreateRoomCommand,
    CreateRoomResult,
    DecideJoinRequestCommand,
    EditableRoomField,
    EditRoomCommand,
    JoinRequestDecision,
    JoinRoomCommand,
    LearningBlockReportCommand,
    MemberRoleChange,
    PlannedBlockProgressResult,
    PlannedBlockProgressView,
    ResolveJoinRequestCommand,
    SessionView,
    StartSessionCommand,
    StartSessionResult,
    SubmitSessionReflectionCommand,
    SubmitSessionReflectionResult,
)


def _integrity_constraint_name(error: IntegrityError) -> str | None:
    original_error = error.orig
    driver_error = original_error.__cause__ if original_error is not None else None
    for candidate in (original_error, driver_error):
        constraint_name = getattr(candidate, "constraint_name", None)
        if isinstance(constraint_name, str):
            return constraint_name
    return None


def _now() -> datetime:
    return datetime.now(UTC)


class RoomService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
    ) -> None:
        self._room_repo = room_repo
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer

    async def create(
        self, actor: ActorContext, command: CreateRoomCommand
    ) -> CreateRoomResult:
        created_at = _now()
        room_id = domain.RoomId(uuid7())
        invitation_code = secrets.token_urlsafe(18)
        room = domain.StudyRoom(
            room_id=room_id,
            owner_id=actor.user_id,
            name=command.name,
            image=command.image,
            description=command.description,
            visibility=command.visibility,
            join_policy=command.join_policy,
            capacity=command.capacity,
            invitation_code=invitation_code,
            created_at=created_at,
        )
        async with self._session_maker.begin() as session:
            await self._room_repo.add(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

        return CreateRoomResult(room_id=room_id, invitation_code=invitation_code)

    async def admit(
        self, actor: ActorContext, command: JoinRoomCommand
    ) -> AdmissionResult:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                command.room_id,
                membership_user_ids=(actor.user_id,),
                pending_request_user_id=actor.user_id,
            )
            request_id: domain.JoinRequestId | None = None
            if room.join_policy is domain.RoomJoinPolicy.OPEN:
                room.join_open(
                    user_id=actor.user_id,
                    at=_now(),
                )
                result = AdmissionResult(status=AdmissionStatus.JOINED)
            else:
                request_id = domain.JoinRequestId(uuid7())
                room.request_join(
                    request_id=request_id,
                    user_id=actor.user_id,
                    at=_now(),
                )
                result = AdmissionResult(
                    status=AdmissionStatus.PENDING, request_id=request_id
                )
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

        return result

    async def accept_join_request(
        self, actor: ActorContext, command: DecideJoinRequestCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                command.room_id,
                membership_user_ids=(actor.user_id,),
                pending_request_id=command.request_id,
            )
            room.accept_join_request(
                request_id=command.request_id, decided_by=actor.user_id, at=_now()
            )
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def reject_join_request(
        self, actor: ActorContext, command: DecideJoinRequestCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                command.room_id,
                membership_user_ids=(actor.user_id,),
                pending_request_id=command.request_id,
            )
            room.reject_join_request(
                request_id=command.request_id, decided_by=actor.user_id, at=_now()
            )
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def leave(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session, room_id, membership_user_ids=(actor.user_id,)
            )
            room.leave(user_id=actor.user_id, at=_now())
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def transfer_ownership(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                command.room_id,
                membership_user_ids=(actor.user_id, command.user_id),
            )
            room.transfer_ownership(
                current_owner_id=actor.user_id,
                new_owner_id=command.user_id,
                at=_now(),
            )
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def assign_admin(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                command.room_id,
                membership_user_ids=(actor.user_id, command.user_id),
            )
            room.assign_admin(
                user_id=command.user_id, assigned_by=actor.user_id, at=_now()
            )
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def remove_admin(
        self, actor: ActorContext, command: ChangeRoomMemberCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                command.room_id,
                membership_user_ids=(actor.user_id, command.user_id),
            )
            room.remove_admin(
                user_id=command.user_id, removed_by=actor.user_id, at=_now()
            )
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def archive(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.archive(archived_by=actor.user_id, at=_now())
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def soft_delete(self, actor: ActorContext, room_id: domain.RoomId) -> None:
        if not actor.is_platform_admin:
            raise errors.StudyAccessDenied("platform administrator required")
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, room_id)
            room.soft_delete(deleted_by=actor.user_id, at=_now())
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )

    async def _required_room_for_update(
        self,
        session: AsyncSession,
        room_id: domain.RoomId,
        *,
        membership_user_ids: tuple[domain.UserId, ...] = (),
        pending_request_id: domain.JoinRequestId | None = None,
        pending_request_user_id: domain.UserId | None = None,
    ) -> domain.StudyRoom:
        room = await self._room_repo.get_by_id(
            session,
            room_id,
            db_lock=DBLock(is_active=True),
            membership_user_ids=membership_user_ids,
            pending_request_id=pending_request_id,
            pending_request_user_id=pending_request_user_id,
        )
        if room is None:
            raise errors.StudyRoomNotFound(str(room_id))
        return room

    async def edit(self, actor: ActorContext, command: EditRoomCommand) -> bool:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(session, command.room_id)
            changed = room.update_configuration(
                updated_by=actor.user_id,
                name=(
                    command.name
                    if EditableRoomField.NAME in command.fields
                    else room.name
                )
                or "",
                image=(
                    (command.image or "")
                    if EditableRoomField.IMAGE in command.fields
                    else room.image
                ),
                description=(
                    command.description
                    if EditableRoomField.DESCRIPTION in command.fields
                    else room.description
                ),
                visibility=(
                    command.visibility
                    if EditableRoomField.VISIBILITY in command.fields
                    and command.visibility is not None
                    else room.visibility
                ),
                join_policy=(
                    command.join_policy
                    if EditableRoomField.JOIN_POLICY in command.fields
                    and command.join_policy is not None
                    else room.join_policy
                ),
                capacity=(
                    command.capacity
                    if EditableRoomField.CAPACITY in command.fields
                    else room.capacity
                ),
                at=_now(),
            )
            if changed:
                await self._room_repo.update(session, room)
                await self._outbox_writer.write(
                    session=session, events=room.collect_events(), schema_version=1
                )
        return changed

    async def decide_join_request(
        self, actor: ActorContext, command: ResolveJoinRequestCommand
    ) -> None:
        decision_command = DecideJoinRequestCommand(
            room_id=command.room_id, request_id=command.request_id
        )
        if command.decision is JoinRequestDecision.ACCEPTED:
            await self.accept_join_request(actor, decision_command)
        else:
            await self.reject_join_request(actor, decision_command)

    async def change_member_role(
        self, actor: ActorContext, command: ChangeMemberRoleCommand
    ) -> None:
        member_command = ChangeRoomMemberCommand(
            room_id=command.room_id, user_id=command.user_id
        )
        if command.role is MemberRoleChange.OWNER:
            await self.transfer_ownership(actor, member_command)
        elif command.role is MemberRoleChange.ADMIN:
            await self.assign_admin(actor, member_command)
        else:
            await self.remove_admin(actor, member_command)

    async def remove_member(
        self, actor: ActorContext, room_id: domain.RoomId, user_id: domain.UserId
    ) -> None:
        async with self._session_maker.begin() as session:
            room = await self._required_room_for_update(
                session,
                room_id,
                membership_user_ids=(actor.user_id, user_id),
            )
            room.remove_member(user_id=user_id, removed_by=actor.user_id, at=_now())
            await self._room_repo.update(session, room)
            await self._outbox_writer.write(
                session=session, events=room.collect_events(), schema_version=1
            )


class SessionService:
    def __init__(
        self,
        room_repo: StudyRoomRepo,
        session_repo: StudySessionRepo,
        reflection_repo: StudyReflectionRepo,
        catalog_lookup: CatalogItemLookup,
        planned_block_lookup: PlannedStudyBlockLookup,
        session_maker: async_sessionmaker[AsyncSession],
        outbox_writer: OutboxWriter,
        max_open_session_minutes: int,
        timer_grace_minutes: int,
        max_timer_minutes: int,
    ) -> None:
        self._room_repo = room_repo
        self._session_repo = session_repo
        self._reflection_repo = reflection_repo
        self._catalog_lookup = catalog_lookup
        self._planned_block_lookup = planned_block_lookup
        self._session_maker = session_maker
        self._outbox_writer = outbox_writer
        self._max_open_session_minutes = max_open_session_minutes
        self._timer_grace_minutes = timer_grace_minutes
        self._max_timer_minutes = max_timer_minutes

    async def start(
        self, actor: ActorContext, command: StartSessionCommand
    ) -> StartSessionResult:
        session_id = domain.SessionId(uuid7())
        started_at = _now()
        if (
            command.mode is domain.StudySessionMode.TIMER
            and command.planned_duration_minutes is not None
            and command.planned_duration_minutes > self._max_timer_minutes
        ):
            raise ValueError(
                f"planned duration cannot exceed {self._max_timer_minutes} minutes"
            )
        try:
            async with self._session_maker.begin() as session:
                room = await self._room_repo.get_session_start_room(
                    session,
                    room_id=command.room_id,
                    user_id=actor.user_id,
                )
                if room is None:
                    raise errors.StudyRoomNotFound(str(command.room_id))

                domain.StudyRoom.assert_session_start_allowed(
                    status=room.status,
                    created_at=room.created_at,
                    has_active_membership=room.has_active_membership,
                    at=started_at,
                )
                if (command.catalog_id is not None) and (
                    command.plan_block_id is not None
                ):
                    raise ValueError(
                        "catalog_id and plan_block_id are mutually exclusive"
                    )

                catalog_id = command.catalog_id
                if command.plan_block_id is not None:
                    resolved_catalog_id = (
                        await self._planned_block_lookup.resolve_catalog_id(
                            session,
                            block_id=command.plan_block_id,
                            student_id=actor.user_id,
                            started_at=started_at,
                        )
                    )
                    if resolved_catalog_id is None:
                        raise errors.StudyPlanBlockUnavailable()

                    catalog_id = domain.CatalogId(resolved_catalog_id)

                if (catalog_id is not None) and (
                    not await self._catalog_lookup.is_active(session, catalog_id)
                ):
                    raise errors.StudyCatalogNotFound(str(catalog_id))

                active_session = await self._session_repo.get_active_for_user(
                    session, actor.user_id
                )
                if (active_session is not None) and (
                    active_session.is_overdue(
                        at=started_at,
                        max_open_session_minutes=self._max_open_session_minutes,
                        timer_grace_minutes=self._timer_grace_minutes,
                    )
                ):
                    active_session.mark_stale(
                        at=started_at,
                        max_open_session_minutes=self._max_open_session_minutes,
                        timer_grace_minutes=self._timer_grace_minutes,
                    )
                    await self._session_repo.mark_stale_if_active(
                        session, active_session
                    )
                    active_session = await self._session_repo.get_active_for_user(
                        session, actor.user_id
                    )
                domain.ActiveSessionPolicy.ensure_can_start(active_session)
                study_session = domain.StudySession(
                    session_id=session_id,
                    room_id=command.room_id,
                    user_id=actor.user_id,
                    started_at=started_at,
                    mode=command.mode,
                    planned_duration_minutes=command.planned_duration_minutes,
                    catalog_id=catalog_id,
                    plan_block_id=command.plan_block_id,
                )
                await self._session_repo.add(session, study_session)
                await self._outbox_writer.write(
                    session=session,
                    events=study_session.collect_events(),
                    schema_version=1,
                )

        except IntegrityError as error:
            if _integrity_constraint_name(error) == "uq_study_active_session_per_user":
                raise domain.SessionNotAllowed(
                    "user already has an active study session"
                ) from error

            raise

        return StartSessionResult(
            session_id=session_id,
            mode=study_session.mode,
            planned_duration_minutes=study_session.planned_duration_minutes,
            started_at=study_session.started_at,
            stale_at=study_session.stale_at(
                max_open_session_minutes=self._max_open_session_minutes,
                timer_grace_minutes=self._timer_grace_minutes,
            ),
        )

    async def complete(
        self, actor: ActorContext, session_id: domain.SessionId
    ) -> domain.SessionId:
        became_stale = False
        async with self._session_maker.begin() as session:
            study_session = await self._session_repo.get_by_id(
                session, session_id, db_lock=DBLock(is_active=True)
            )
            if study_session is None:
                raise errors.StudySessionNotFound(str(session_id))
            if study_session.user_id != actor.user_id:
                raise errors.StudyAccessDenied("session belongs to another user")
            at = _now()
            if study_session.status is domain.StudySessionStatus.STALE:
                raise domain.SessionNotAllowed(
                    "stale study session cannot be completed"
                )
            if (
                study_session.status is domain.StudySessionStatus.ACTIVE
                and study_session.is_overdue(
                    at=at,
                    max_open_session_minutes=self._max_open_session_minutes,
                    timer_grace_minutes=self._timer_grace_minutes,
                )
            ):
                study_session.mark_stale(
                    at=at,
                    max_open_session_minutes=self._max_open_session_minutes,
                    timer_grace_minutes=self._timer_grace_minutes,
                )
                await self._session_repo.update(session, study_session)
                became_stale = True
            elif study_session.status is domain.StudySessionStatus.ACTIVE:
                study_session.complete(at=at)
                await self._session_repo.update(session, study_session)
                await self._outbox_writer.write(
                    session=session,
                    events=study_session.collect_events(),
                    schema_version=1,
                )
        if became_stale:
            raise domain.SessionNotAllowed("stale study session cannot be completed")
        return session_id

    async def get_active_session(
        self, actor: ActorContext, user_id: domain.UserId | None = None
    ) -> SessionView | None:
        requested_user = user_id or actor.user_id
        if (requested_user != actor.user_id) and (not actor.is_platform_admin):
            raise errors.StudyAccessDenied("users may only view their own sessions")

        at = _now()
        async with self._session_maker.begin() as session:
            study_session = await self._session_repo.get_active_for_user(
                session, requested_user
            )
            if (study_session is not None) and (
                study_session.is_overdue(
                    at=at,
                    max_open_session_minutes=self._max_open_session_minutes,
                    timer_grace_minutes=self._timer_grace_minutes,
                )
            ):
                study_session.mark_stale(
                    at=at,
                    max_open_session_minutes=self._max_open_session_minutes,
                    timer_grace_minutes=self._timer_grace_minutes,
                )
                await self._session_repo.mark_stale_if_active(session, study_session)
                study_session = await self._session_repo.get_active_for_user(
                    session, requested_user
                )

        if study_session is None:
            return None

        return SessionView(
            session_id=study_session.session_id,
            room_id=study_session.room_id,
            user_id=study_session.user_id,
            status=study_session.status,
            started_at=study_session.started_at,
            mode=study_session.mode,
            planned_duration_minutes=study_session.planned_duration_minutes,
            stale_at=study_session.stale_at(
                max_open_session_minutes=self._max_open_session_minutes,
                timer_grace_minutes=self._timer_grace_minutes,
            ),
            completed_at=study_session.completed_at,
            catalog_id=study_session.catalog_id,
            plan_block_id=study_session.plan_block_id,
        )

    async def submit_reflection(
        self, actor: ActorContext, command: SubmitSessionReflectionCommand
    ) -> SubmitSessionReflectionResult:
        async with self._session_maker.begin() as session:
            study_session = await self._session_repo.get_by_id(
                session, command.session_id, db_lock=DBLock(is_active=True)
            )
            if study_session is None:
                raise errors.StudySessionNotFound(str(command.session_id))

            if study_session.user_id != actor.user_id:
                raise errors.StudyAccessDenied("session belongs to another user")

            if study_session.status is not domain.StudySessionStatus.COMPLETED:
                raise domain.SessionNotAllowed(
                    "reflection requires a completed study session"
                )

            existing = await self._reflection_repo.get_by_session_id(
                session, command.session_id
            )
            if existing is not None:
                if not existing.matches_lesson_submission(
                    lesson_key=command.lesson_key,
                    subject_keys=command.subject_keys,
                    custom_lesson=command.custom_lesson,
                ):
                    raise domain.SessionReflectionAlreadySubmitted()
                return SubmitSessionReflectionResult(
                    reflection_id=existing.reflection_id,
                    question_key=existing.question_key,
                )

            created_at = _now()
            lesson_context = domain.SessionReflection.lesson_context_for(
                lesson_key=command.lesson_key,
                subject_keys=command.subject_keys,
                custom_lesson=command.custom_lesson,
            )
            counts = await self._reflection_repo.question_counts(
                session,
                user_id=actor.user_id,
                lesson_context=lesson_context,
            )
            minimum = min(
                counts.get(question, 0) for question in domain.ReflectionQuestionKey
            )
            least_presented = [
                question
                for question in domain.ReflectionQuestionKey
                if counts.get(question, 0) == minimum
            ]
            question_key = secrets.choice(least_presented)
            reflection = domain.SessionReflection(
                reflection_id=domain.ReflectionId(uuid7()),
                session_id=command.session_id,
                user_id=actor.user_id,
                lesson_key=command.lesson_key,
                subject_keys=command.subject_keys,
                custom_lesson=command.custom_lesson,
                question_key=question_key,
                created_at=created_at,
            )
            await self._reflection_repo.add(session, reflection)
            return SubmitSessionReflectionResult(
                reflection_id=reflection.reflection_id,
                question_key=reflection.question_key,
            )

    async def answer_reflection(
        self, actor: ActorContext, command: AnswerSessionReflectionCommand
    ) -> None:
        async with self._session_maker.begin() as session:
            reflection = await self._reflection_repo.get_by_id(
                session, command.reflection_id, db_lock=DBLock(is_active=True)
            )
            if reflection is None:
                raise errors.StudySessionReflectionNotFound(str(command.reflection_id))
            if reflection.user_id != actor.user_id:
                raise errors.StudyAccessDenied("reflection belongs to another user")
            previous_answer = reflection.answer_key
            reflection.answer(answer_key=command.answer_key, at=_now())
            if previous_answer is None:
                await self._reflection_repo.update(session, reflection)


class PlannedBlockReportingService:
    def __init__(
        self,
        *,
        session_repo: StudySessionRepo,
        counselor_lookup: CounselorAssignmentLookup,
        report_writer: LearningBlockReportWriter,
        session_maker: async_sessionmaker[AsyncSession],
        max_open_session_minutes: int,
        timer_grace_minutes: int,
    ) -> None:
        self._session_repo = session_repo
        self._counselor_lookup = counselor_lookup
        self._report_writer = report_writer
        self._session_maker = session_maker
        self._max_open_session_minutes = max_open_session_minutes
        self._timer_grace_minutes = timer_grace_minutes

    async def query_own(
        self,
        actor: ActorContext,
        block_ids: tuple[domain.PlanBlockId, ...],
    ) -> PlannedBlockProgressResult:
        if not actor.is_student:
            raise errors.StudyAccessDenied("a student account is required")
        return await self._query(actor.user_id, block_ids)

    async def query_student(
        self,
        actor: ActorContext,
        student_id: domain.UserId,
        block_ids: tuple[domain.PlanBlockId, ...],
    ) -> PlannedBlockProgressResult:
        if not actor.is_counselor:
            raise errors.StudyAccessDenied("a counselor account is required")
        async with self._session_maker.begin() as session:
            assigned = await self._counselor_lookup.is_assigned(
                session,
                counselor_id=actor.user_id,
                student_id=student_id,
            )
            if not assigned:
                raise errors.StudyAccessDenied(
                    "counselor is not assigned to this student"
                )
            return await self._query_in_session(session, student_id, block_ids)

    async def report(
        self,
        actor: ActorContext,
        block_id: domain.PlanBlockId,
        command: LearningBlockReportCommand,
    ) -> LearningBlockReportResult:
        if not actor.is_student:
            raise errors.StudyAccessDenied("a student account is required")
        at = _now()
        async with self._session_maker.begin() as session:
            if (command.incomplete_reason is not None) and (
                await self._session_repo.has_active_for_planned_block(
                    session,
                    user_id=actor.user_id,
                    plan_block_id=block_id,
                    max_open_session_minutes=self._max_open_session_minutes,
                    timer_grace_minutes=self._timer_grace_minutes,
                )
            ):
                raise domain.SessionNotAllowed(
                    "complete the active linked session before reporting a reason"
                )
            durations = await self._session_repo.completed_seconds_by_planned_blocks(
                session, user_id=actor.user_id, plan_block_ids=(block_id,)
            )
            return await self._report_writer.write(
                session,
                student_id=actor.user_id,
                block_id=block_id,
                completed_seconds=durations.get(block_id, 0),
                at=at,
                note=command.note,
                incomplete_reason=command.incomplete_reason,
                incomplete_reason_other_note=(command.incomplete_reason_other_note),
            )

    async def _query(
        self,
        user_id: domain.UserId,
        block_ids: tuple[domain.PlanBlockId, ...],
    ) -> PlannedBlockProgressResult:
        async with self._session_maker.begin() as session:
            return await self._query_in_session(session, user_id, block_ids)

    async def _query_in_session(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
        block_ids: tuple[domain.PlanBlockId, ...],
    ) -> PlannedBlockProgressResult:
        calculated_at = _now()
        durations = await self._session_repo.completed_seconds_by_planned_blocks(
            session, user_id=user_id, plan_block_ids=block_ids
        )
        return PlannedBlockProgressResult(
            items=tuple(
                PlannedBlockProgressView(
                    plan_block_id=block_id,
                    completed_seconds=durations.get(block_id, 0),
                )
                for block_id in block_ids
            ),
            calculated_at=calculated_at,
        )
