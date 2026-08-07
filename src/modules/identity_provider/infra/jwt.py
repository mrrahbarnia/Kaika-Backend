from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from ..types import AccessTokenPayload, RefreshTokenPayload


class JWT:
    def __init__(self, secret_key: str, algorithm: str) -> None:
        self._secret_key = secret_key
        self._algorithm = algorithm

    def create_access_token(
        self, token_payload: AccessTokenPayload, access_token_expires_minute: int
    ) -> str:
        expires_delta = timedelta(minutes=access_token_expires_minute)

        now = datetime.now(tz=UTC)

        expire_time = now + expires_delta

        payload: dict[str, Any] = {
            "user_id": str(token_payload["user_id"]),
            "iat": now,
            "exp": expire_time,
            "type": "access",
        }

        return jwt.encode(
            payload=payload,
            key=self._secret_key,
            algorithm=self._algorithm,
        )

    def create_refresh_token(
        self, token_payload: RefreshTokenPayload, refresh_token_expires_day: int
    ) -> str:
        expires_delta = timedelta(days=refresh_token_expires_day)

        now = datetime.now(tz=UTC)

        expire_time = now + expires_delta

        payload: dict[str, Any] = {
            "user_id": str(token_payload["user_id"]),
            "iat": now,
            "exp": expire_time,
            "type": "refresh",
        }

        return jwt.encode(
            payload=payload,
            key=self._secret_key,
            algorithm=self._algorithm,
        )
