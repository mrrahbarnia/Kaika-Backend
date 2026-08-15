from typing import Annotated

from fastapi import Cookie, Depends

from src.core.config import ENVS

from ....infra import JWT, PasswordEncryptor, UserRepo
from ....types import RefreshTokenPayload


def get_password_encryptor() -> PasswordEncryptor:
    return PasswordEncryptor()


def get_jwt_service() -> JWT:
    return JWT(secret_key=ENVS.JWT.SECRET_KEY, algorithm=ENVS.JWT.ALGORITHM)


def get_repo() -> UserRepo:
    return UserRepo()


def get_refresh_token_payload(
    jwt_service: Annotated[JWT, Depends(get_jwt_service)],
    refresh_token: Annotated[str, Cookie()],
) -> RefreshTokenPayload:
    return jwt_service.verify_refresh_token(refresh_token)
