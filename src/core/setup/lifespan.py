import logging
import typing as T
from contextlib import asynccontextmanager
from logging.config import dictConfig

from fastapi import FastAPI

from src.shared.infra import REDIS_CLIENT

from .logger import LogConfig

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> T.AsyncGenerator[None, None]:
    # ============================== On startup
    dictConfig(LogConfig().model_dump())
    logger.info("Logger is running...")

    logger.info("Application is running...")

    try:
        yield
    finally:
        # ============================== On shutdown
        await REDIS_CLIENT.aclose()
        logger.info("Application is shutting down...")
