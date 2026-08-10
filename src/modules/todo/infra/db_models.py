from datetime import UTC, datetime

import sqlalchemy as sa
import sqlalchemy.orm as so
from uuid6 import uuid7

from src.modules.identity_provider.domain import UserID
from src.shared.infra import BaseModel

from ..domain import TodoID


class Todo(BaseModel):
    __tablename__ = "todos"

    title: so.Mapped[str] = so.mapped_column(sa.String(255))
    description: so.Mapped[str | None] = so.mapped_column(sa.Text)
    user_id: so.Mapped[UserID] = so.mapped_column(sa.ForeignKey("users.id"), index=True)
    is_done: so.Mapped[bool] = so.mapped_column(default=False)

    created_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC)
    )
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC), onupdate=lambda: datetime.now(tz=UTC)
    )
    id: so.Mapped[TodoID] = so.mapped_column(primary_key=True, default=lambda: uuid7())
