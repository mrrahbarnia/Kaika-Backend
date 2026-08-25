import logging
import typing as T
from contextlib import asynccontextmanager
from logging.config import dictConfig

from fastapi import FastAPI

from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.gamification.application import GamificationBootstrapService
from src.modules.gamification.infra import PostgresGamificationRepository
from src.modules.learning_catalog.application import LearningCatalogBootstrapService
from src.modules.learning_catalog.infra import LearningCatalogRepository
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

    catalog_result = await LearningCatalogBootstrapService(
        repo=LearningCatalogRepository(),
        session_maker=SESSION_MAKER,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    ).reconcile()
    logger.info(
        "Learning catalog is reconciled.",
        extra={
            "learning_catalog_version": catalog_result.version,
            "learning_catalog_changed": catalog_result.changed,
        },
    )

    logger.info("Application is running...")

    try:
        yield
    finally:
        # ============================== On shutdown
        await REDIS_CLIENT.aclose()
        logger.info("Application is shutting down...")
