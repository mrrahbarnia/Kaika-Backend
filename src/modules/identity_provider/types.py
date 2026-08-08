from typing import TypedDict

from .domain import RoleEnum, UserID


class AccessTokenPayload(TypedDict):
    user_id: UserID
    role: RoleEnum


class RefreshTokenPayload(TypedDict):
    user_id: UserID
    role: RoleEnum
