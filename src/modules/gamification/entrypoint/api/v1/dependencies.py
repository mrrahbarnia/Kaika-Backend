from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.shared.entrypoint.dependencies import get_session_maker

from ....application import GamificationQueryService, GamificationService
from ....infra import PostgresGamificationRepository


def get_gamification_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
) -> GamificationService:
    settings = ENVS.GAMIFICATION
    return GamificationService(
        repo=PostgresGamificationRepository(),
        session_maker=session_maker,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
        max_frozen_days=settings.MAX_FROZEN_DAYS,
        daily_study_minutes=settings.DAILY_STUDY_MINUTES,
        xp_half_units_per_minute=settings.xp_half_units_per_minute,
        max_xp_session_minutes=settings.MAX_XP_SESSION_MINUTES,
        exam_analysis_xp=settings.EXAM_ANALYSIS_XP,
        # [v2] rest_max_days=settings.REST_MAX_DAYS,
        # [v2] rest_lead_hours=settings.REST_LEAD_HOURS,
        # [v2] rest_cooldown_days=settings.REST_COOLDOWN_DAYS,
        finalization_grace_minutes=settings.FINALIZATION_GRACE_MINUTES,
    )


def get_gamification_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
) -> GamificationQueryService:
    return GamificationQueryService(
        repo=PostgresGamificationRepository(),
        session_maker=session_maker,
    )
