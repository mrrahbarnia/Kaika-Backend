from datetime import UTC, datetime

import sqlalchemy as sa
import sqlalchemy.orm as so
from uuid6 import uuid7

from src.shared.infra import BaseModel

from ..domain import UserID


class User(BaseModel):
    __tablename__ = "users"
    hashed_password: so.Mapped[str] = so.mapped_column(sa.String(255))
    phone_number: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    last_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    first_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    is_active: so.Mapped[bool] = so.mapped_column(default=False)
    created_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC)
    )
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC), onupdate=lambda: datetime.now(tz=UTC)
    )
    id: so.Mapped[UserID] = so.mapped_column(primary_key=True, default=lambda: uuid7())
