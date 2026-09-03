from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

import jwt

from .. import domain

if TYPE_CHECKING:
    from ..application.models import TokenIdentity


class InvalidRefreshToken(Exception): ...


class InvalidAccessToken(Exception): ...


class InvalidRegistrationToken(Exception): ...


class JWT:
    def __init__(
        self,
        *,
        secret_key: str,
        algorithm: str,
        access_expires_minutes: int,
        refresh_expires_days: int,
    ) -> None:
        self._secret_key = secret_key
        self._algorithm = algorithm
        self._access_expires_minutes = access_expires_minutes
        self._refresh_expires_days = refresh_expires_days

    def create_access(self, identity: TokenIdentity) -> str:
        now = datetime.now(tz=UTC)

        payload: dict[str, object] = {
            "sub": str(identity.user_id),
            "role": identity.role.value,
            "iat": now,
            "exp": now + timedelta(minutes=self._access_expires_minutes),
            "type": "access",
        }

        return jwt.encode(  # # type: ignore[attr-defined]
            payload=payload,
            key=self._secret_key,
            algorithm=self._algorithm,
        )

    def create_refresh(self, user_id: domain.UserId) -> str:
        now = datetime.now(tz=UTC)

        payload: dict[str, object] = {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(days=self._refresh_expires_days),
            "type": "refresh",
        }

        return jwt.encode(  # # type: ignore[attr-defined]
            payload=payload,
            key=self._secret_key,
            algorithm=self._algorithm,
        )

    def create_registration(self, user_id: domain.UserId) -> str:
        now = datetime.now(tz=UTC)
        payload: dict[str, object] = {
            "sub": str(user_id),
            "iat": now,
            "exp": now + timedelta(days=self._refresh_expires_days),
            "type": "registration",
        }
        return jwt.encode(  # # type: ignore[attr-defined]
            payload=payload,
            key=self._secret_key,
            algorithm=self._algorithm,
        )

    def decode_registration(self, token: str) -> domain.UserId:
        try:
            decoded = self._decode(token)
            if decoded.get("type") != "registration":
                raise ValueError
            return domain.UserId(UUID(str(decoded["sub"])))
        except (KeyError, TypeError, ValueError, jwt.PyJWTError) as error:
            raise InvalidRegistrationToken from error

    def decode_refresh(self, token: str) -> domain.UserId:
        try:
            decoded = self._decode(token)
            if decoded.get("type") != "refresh":
                raise ValueError

            return domain.UserId(UUID(str(decoded["sub"])))

        except (KeyError, TypeError, ValueError, jwt.PyJWTError) as error:
            raise InvalidRefreshToken from error

    def decode_access(self, token: str) -> TokenIdentity:
        from ..application.models import TokenIdentity

        try:
            decoded = self._decode(token)
            if decoded.get("type") != "access":
                raise ValueError

            return TokenIdentity(
                user_id=domain.UserId(UUID(str(decoded["sub"]))),
                role=domain.PlatformRole(str(decoded["role"])),
            )

        except (KeyError, TypeError, ValueError, jwt.PyJWTError) as error:
            raise InvalidAccessToken from error

    def _decode(self, token: str) -> dict[str, object]:
        return jwt.decode(  # # type: ignore[attr-defined]
            token,
            key=self._secret_key,
            algorithms=[self._algorithm],
            options={"verify_signature": True, "verify_exp": True},
        )
