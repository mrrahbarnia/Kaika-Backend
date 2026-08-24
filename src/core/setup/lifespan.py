import logging
import typing as T
from contextlib import asynccontextmanager
from logging.config import dictConfig

from fastapi import FastAPI

from src.modules.gamification.application import GamificationBootstrapService
from src.modules.gamification.infra import PostgresGamificationRepository
from src.shared.infra import REDIS_CLIENT, SESSION_MAKER

from .logger import LogConfig

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> T.AsyncGenerator[None, None]:
    # ============================== On startup
    dictConfig(LogConfig().model_dump())
    logger.info("Logger is running...")

    inserted_definitions = await GamificationBootstrapService(
        repo=PostgresGamificationRepository(), session_maker=SESSION_MAKER
    ).seed_required_data()
    logger.info(
        "Required application data is available.",
        extra={"inserted_gamification_achievement_definitions": inserted_definitions},
    )

    logger.info("Application is running...")

    try:
        yield
    finally:
        # ============================== On shutdown
        await REDIS_CLIENT.aclose()
        logger.info("Application is shutting down...")
