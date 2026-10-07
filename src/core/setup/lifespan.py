import logging
import typing as T
from contextlib import asynccontextmanager
from logging.config import dictConfig

from fastapi import FastAPI

from src.modules.events import OutboxWriter
from src.modules.events.infrastructure import PostgresEventRepo
from src.modules.gamification.application import GamificationBootstrapService
from src.modules.gamification.infra import PostgresGamificationRepository
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    LearningDirectoryRepository,
    get_bundled_directory_manifests,
)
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

    directory_manifests = get_bundled_directory_manifests()
    directory_bootstrap = LearningDirectoryBootstrapService(
        repo=LearningDirectoryRepository(),
        session_maker=SESSION_MAKER,
        outbox_writer=OutboxWriter(PostgresEventRepo()),
    )
    inserted_directory_state = await directory_bootstrap.seed_required_data()
    logger.info(
        "Required learning directory data is available.",
        extra={"inserted_learning_directory_state": inserted_directory_state},
    )

    directory_result = await directory_bootstrap.reconcile(
        catalog_manifest=directory_manifests.catalog,
        instructor_manifest=directory_manifests.instructors,
        resource_manifest=directory_manifests.resources,
        academic_manifest=directory_manifests.academic,
    )
    logger.info(
        "Learning directory is reconciled.",
        extra={
            "learning_directory_catalog_version": (directory_result.catalog.version),
            "learning_directory_catalog_changed": (directory_result.catalog.changed),
            "learning_directory_instructor_version": (
                directory_result.instructors.version
            ),
            "learning_directory_instructors_changed": (
                directory_result.instructors.changed
            ),
            "learning_directory_resource_version": (directory_result.resources.version),
            "learning_directory_resources_changed": (
                directory_result.resources.changed
            ),
            "learning_directory_academic_version": directory_result.academic.version,
            "learning_directory_academic_changed": directory_result.academic.changed,
        },
    )

    logger.info("Application is running...")

    try:
        yield
    finally:
        # ============================== On shutdown
        await REDIS_CLIENT.aclose()
        logger.info("Application is shutting down...")
