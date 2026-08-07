from fastapi import FastAPI

from src.core.config import ENVS
from src.shared.const import Environment

from .lifespan import lifespan

app: FastAPI = FastAPI(
    title="Product",
    description="",
    version="0.0.1",
    docs_url=None
    if ENVS.ENVIRONMENT == Environment.PRODUCTION
    else ENVS.FASTAPI.DOCS_URL,
    openapi_url=None
    if ENVS.ENVIRONMENT == Environment.PRODUCTION
    else ENVS.FASTAPI.OPENAPI_URL,
    redoc_url=None
    if ENVS.ENVIRONMENT == Environment.PRODUCTION
    else ENVS.FASTAPI.REDOC_URL,
    lifespan=lifespan,
)
