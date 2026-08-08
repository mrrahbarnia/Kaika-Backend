from typing import Annotated

import jwt
from fastapi import Cookie

from src.core.config import ENVS

from ....domain import UserID
from ....infra import JWT, PasswordEncryptor, UserRepo
from ....types import RefreshTokenPayload


def get_password_encryptor() -> PasswordEncryptor:
    return PasswordEncryptor()


def get_jwt_service() -> JWT:
    return JWT(secret_key=ENVS.JWT.SECRET_KEY, algorithm=ENVS.JWT.ALGORITHM)


def get_repo() -> UserRepo:
    return UserRepo()


class InvalidRefreshToken(Exception): ...


def get_refresh_token_payload(
    refresh_token: Annotated[str, Cookie()],
) -> RefreshTokenPayload:
    token = refresh_token
    print(f"{token=}")
    if token is None:
        raise InvalidRefreshToken

    try:
        payload = jwt.decode(
            token,
            key=ENVS.JWT.SECRET_KEY,
            algorithms=[ENVS.JWT.ALGORITHM],
        )

        if payload.get("type") != "refresh":
            raise ValueError("Token is not a refresh token")

        return RefreshTokenPayload(
            user_id=UserID(payload["user_id"]),
        )

    except Exception:
        raise InvalidRefreshToken
