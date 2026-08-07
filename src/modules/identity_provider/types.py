from typing import TypedDict

from .domain import UserID


class AccessTokenPayload(TypedDict):
    user_id: UserID


class RefreshTokenPayload(TypedDict):
    user_id: UserID
