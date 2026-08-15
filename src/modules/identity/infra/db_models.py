from datetime import UTC, datetime

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.types import Enum
from uuid6 import uuid7

from src.shared.infra import BaseModel

from ..domain import RoleEnum, UserID


class Role(BaseModel):
    __tablename__ = "roles"
    name: so.Mapped[RoleEnum] = so.mapped_column(Enum(RoleEnum), primary_key=True)


class User(BaseModel):
    __tablename__ = "users"
    # TODO - Later we separate some properties into another table named profiles
    hashed_password: so.Mapped[str] = so.mapped_column(sa.String(255))
    phone_number: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    last_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    first_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    role_name: so.Mapped[RoleEnum] = so.mapped_column(
        sa.ForeignKey(f"{Role.__tablename__}.name"), default=RoleEnum.USER
    )
    is_active: so.Mapped[bool] = so.mapped_column(default=False)
    created_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC)
    )
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC), onupdate=lambda: datetime.now(tz=UTC)
    )
    id: so.Mapped[UserID] = so.mapped_column(primary_key=True, default=lambda: uuid7())
