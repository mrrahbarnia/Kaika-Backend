from typing import Annotated

from fastapi import Depends, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity_provider.entrypoint.api.v1.dependencies import get_jwt_service
from src.modules.identity_provider.infra import JWT
from src.modules.identity_provider.types import AccessTokenPayload

from ..infra import SESSION_MAKER

security = HTTPBearer(auto_error=True)


def get_token_payload(
    jwt_service: Annotated[JWT, Depends(get_jwt_service)],
    credentials: Annotated[HTTPAuthorizationCredentials, Security(security)],
) -> AccessTokenPayload:
    token = credentials.credentials

    return jwt_service.verify_access_token(token)


def get_session_maker() -> async_sessionmaker[AsyncSession]:
    return SESSION_MAKER
