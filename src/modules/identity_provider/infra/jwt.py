from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from ..types import AccessTokenPayload, RefreshTokenPayload


class InvalidRefreshToken(Exception): ...


class InvalidAccessToken(Exception): ...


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
            "role": token_payload["role"],
            "iat": now,
            "exp": expire_time,
            "type": "access",
        }

        return jwt.encode(  # # type: ignore[misc]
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
            "role": token_payload["role"],
            "iat": now,
            "exp": expire_time,
            "type": "refresh",
        }

        return jwt.encode(  # # type: ignore[misc]
            payload=payload,
            key=self._secret_key,
            algorithm=self._algorithm,
        )

    def verify_refresh_token(self, refresh_token: str | None) -> RefreshTokenPayload:
        if refresh_token is None:
            raise InvalidRefreshToken

        try:
            decoded = jwt.decode(  # # type: ignore[misc]
                refresh_token,
                key=self._secret_key,
                algorithms=[self._algorithm],
                options={
                    "verify_signature": True,
                    "verify_exp": True,
                },
            )

            if decoded.get("type") != "refresh":
                raise ValueError("Token is not a refresh token")

            return RefreshTokenPayload(
                user_id=decoded["user_id"],
                role=decoded["role"],
            )

        except Exception:
            raise InvalidRefreshToken

    def verify_access_token(self, access_token: str) -> AccessTokenPayload:
        try:
            decoded: AccessTokenPayload = jwt.decode(  # type: ignore
                access_token,
                key=self._secret_key,
                algorithms=[self._algorithm],
                options={
                    "verify_signature": True,
                    "verify_exp": True,
                },
            )

            payload = AccessTokenPayload(
                user_id=decoded["user_id"],
                role=decoded["role"],
            )

            return payload

        except Exception:
            raise InvalidAccessToken
