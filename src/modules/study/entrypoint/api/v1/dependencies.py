from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.counselor_relations.application import CounselorAssignmentLookup
from src.modules.counselor_relations.infra import PostgresCounselorAssignmentLookup
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity.application import (
    ActiveStudentProfileLookup,
    StudentCurriculumLookup,
)
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_active_student_profile_lookup,
    get_student_curriculum_lookup,
)
from src.modules.learning_directory.application import CurriculumLookup
from src.modules.learning_directory.entrypoint.api.v1.dependencies import (
    get_curriculum_lookup,
)
from src.modules.study_planning.application import PlannedStudyBlockLookup
from src.modules.study_planning.entrypoint.api.v1.dependencies import (
    get_planned_study_block_lookup,
)
from src.shared.entrypoint.dependencies import get_session_maker

from ....application import (
    PlannedBlockReportingService,
    RoomService,
    SessionService,
    StudyQueryService,
)
from ....infra import (
    StudyReadRepo,
    StudyReflectionRepo,
    StudyRoomRepo,
    StudySessionRepo,
)


def get_room_repo() -> StudyRoomRepo:
    return StudyRoomRepo()


def get_session_repo() -> StudySessionRepo:
    return StudySessionRepo()


def get_read_repo() -> StudyReadRepo:
    return StudyReadRepo()


def get_reflection_repo() -> StudyReflectionRepo:
    return StudyReflectionRepo()


def get_counselor_lookup() -> CounselorAssignmentLookup:
    return PostgresCounselorAssignmentLookup()


def get_room_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[StudyRoomRepo, Depends(get_room_repo)],
) -> RoomService:
    return RoomService(
        room_repo=room_repo,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )


def get_session_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[StudyRoomRepo, Depends(get_room_repo)],
    session_repo: Annotated[StudySessionRepo, Depends(get_session_repo)],
    reflection_repo: Annotated[StudyReflectionRepo, Depends(get_reflection_repo)],
    planned_block_lookup: Annotated[
        PlannedStudyBlockLookup, Depends(get_planned_study_block_lookup)
    ],
    curriculum_lookup: Annotated[CurriculumLookup, Depends(get_curriculum_lookup)],
    student_curriculum_lookup: Annotated[
        StudentCurriculumLookup, Depends(get_student_curriculum_lookup)
    ],
) -> SessionService:
    return SessionService(
        room_repo=room_repo,
        session_repo=session_repo,
        reflection_repo=reflection_repo,
        planned_block_lookup=planned_block_lookup,
        curriculum_lookup=curriculum_lookup,
        student_curriculum_lookup=student_curriculum_lookup,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_open_session_minutes=ENVS.STUDY.MAX_OPEN_SESSION_MINUTES,
        timer_grace_minutes=ENVS.STUDY.TIMER_GRACE_MINUTES,
        max_timer_minutes=ENVS.STUDY.MAX_TIMER_MINUTES,
    )


def get_study_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    room_repo: Annotated[StudyRoomRepo, Depends(get_room_repo)],
    read_repo: Annotated[StudyReadRepo, Depends(get_read_repo)],
    student_lookup: Annotated[
        ActiveStudentProfileLookup, Depends(get_active_student_profile_lookup)
    ],
) -> StudyQueryService:
    return StudyQueryService(
        room_repo=room_repo,
        read_repo=read_repo,
        session_maker=session_maker,
        max_open_session_minutes=ENVS.STUDY.MAX_OPEN_SESSION_MINUTES,
        timer_grace_minutes=ENVS.STUDY.TIMER_GRACE_MINUTES,
        student_lookup=student_lookup,
    )


def get_planned_block_reporting_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    session_repo: Annotated[StudySessionRepo, Depends(get_session_repo)],
    counselor_lookup: Annotated[
        CounselorAssignmentLookup, Depends(get_counselor_lookup)
    ],
) -> PlannedBlockReportingService:
    return PlannedBlockReportingService(
        session_repo=session_repo,
        counselor_lookup=counselor_lookup,
        session_maker=session_maker,
    )
