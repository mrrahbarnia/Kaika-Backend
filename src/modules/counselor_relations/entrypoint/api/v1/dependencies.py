from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.identity.application import (
    ActiveStudentProfileLookup,
    CounselorInvitationRecipientLookup,
)
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_active_student_profile_lookup,
    get_counselor_invitation_recipient_lookup,
)
from src.modules.learning_directory.application import CurriculumLookup
from src.modules.learning_directory.entrypoint.api.v1.dependencies import (
    get_curriculum_lookup,
)
from src.shared.entrypoint.dependencies import get_session_maker

from ....application import CounselorRelationQueryService, CounselorRelationService
from ....infra import CounselorRelationRepository


def get_repo() -> CounselorRelationRepository:
    return CounselorRelationRepository()


def get_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[CounselorRelationRepository, Depends(get_repo)],
    student_lookup: Annotated[
        ActiveStudentProfileLookup, Depends(get_active_student_profile_lookup)
    ],
    counselor_lookup: Annotated[
        CounselorInvitationRecipientLookup,
        Depends(get_counselor_invitation_recipient_lookup),
    ],
) -> CounselorRelationService:
    return CounselorRelationService(
        repo=repo,
        student_lookup=student_lookup,
        counselor_lookup=counselor_lookup,
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_pending_invitations=ENVS.COUNSELOR_RELATIONS.MAX_PENDING_INVITATIONS,
    )


def get_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[CounselorRelationRepository, Depends(get_repo)],
    curriculum_lookup: Annotated[CurriculumLookup, Depends(get_curriculum_lookup)],
) -> CounselorRelationQueryService:
    return CounselorRelationQueryService(
        repo=repo,
        curriculum_lookup=curriculum_lookup,
        session_maker=session_maker,
    )
