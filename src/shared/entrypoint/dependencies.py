from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT

from ..infra import REDIS_CLIENT, SESSION_MAKER

security = HTTPBearer(auto_error=True)
optional_security = HTTPBearer(auto_error=False)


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


def get_optional_token_payload(
    jwt_service: Annotated[JWT, Depends(get_jwt_service)],
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(optional_security)
    ],
) -> TokenIdentity | None:
    if credentials is None:
        return None
    return jwt_service.decode_access(credentials.credentials)


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    return SESSION_MAKER


def get_redis_client() -> Redis:
    return REDIS_CLIENT
