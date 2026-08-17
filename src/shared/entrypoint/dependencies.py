from collections.abc import AsyncGenerator
from typing import Annotated, cast

from fastapi import Depends, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT

from ..infra import REDIS_CLIENT, SESSION_MAKER

security = HTTPBearer(auto_error=True)


def get_jwt_service() -> JWT:
    return JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    )


def get_token_payload(
    jwt_service: Annotated[JWT, Depends(get_jwt_service)],
    credentials: Annotated[HTTPAuthorizationCredentials, Security(security)],
) -> TokenIdentity:
    token = credentials.credentials

    return jwt_service.decode_access(token)


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    return SESSION_MAKER


async def redis_conn() -> AsyncGenerator[Redis, None]:
    try:
        yield REDIS_CLIENT
    finally:
        await REDIS_CLIENT.aclose()


def get_redis_client(request: Request) -> Redis:
    redis_client = getattr(request.app.state, "redis_client", None)
    if redis_client is None:
        raise RuntimeError("Redis client is not initialized")
    return cast(Redis, redis_client)
