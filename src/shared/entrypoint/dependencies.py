# from typing import Annotated

# from fastapi import Security
# from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
# from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
# from src.modules.auth.infra import JWT_INSTANCE
# from src.modules.auth.types import UserID

# from ..infra import SESSION_MAKER

# security = HTTPBearer(auto_error=True)


class InvalidToken(Exception): ...


# def get_authenticated_user_id(
#     credentials: Annotated[HTTPAuthorizationCredentials, Security(security)],
# ) -> UserID:
#     token = credentials.credentials

#     payload = JWT_INSTANCE.verify_token(token)

#     if payload is None:
#         raise InvalidToken

#     return payload.get("user_id")


# def get_session_maker() -> async_sessionmaker[AsyncSession]:
#     return SESSION_MAKER
