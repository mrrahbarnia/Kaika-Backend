from datetime import UTC, datetime

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.types import Enum
from uuid6 import uuid7

from src.modules.identity_provider.domain import UserID
from src.modules.identity_provider.infra.db_models import User
from src.shared.infra import BaseModel

from ..domain import RoomID
from ..domain.value_objects import (
    CategoryID,
    RoomMemberRole,
    RoomMemberStatus,
    RoomPrivacy,
    StudySessionID,
)


class Category(BaseModel):
    __tablename__ = "categories"
    __table_args__ = (sa.UniqueConstraint("name", "parent_id"),)
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    parent_id: so.Mapped[CategoryID | None] = so.mapped_column(
        sa.ForeignKey("categories.id"), index=True
    )
    id: so.Mapped[CategoryID] = so.mapped_column(
        primary_key=True, default=lambda: uuid7()
    )


class Room(BaseModel):
    __tablename__ = "rooms"

    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    description: so.Mapped[str | None] = so.mapped_column(sa.Text)
    invite_code: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    privacy: so.Mapped[RoomPrivacy] = so.mapped_column(Enum(RoomPrivacy))
    owner_id: so.Mapped[UserID] = so.mapped_column(
        sa.ForeignKey(f"{User.__tablename__}.id")
    )
    created_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC)
    )
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC), onupdate=lambda: datetime.now(tz=UTC)
    )
    id: so.Mapped[RoomID] = so.mapped_column(primary_key=True, default=lambda: uuid7())


class RoomCategory(BaseModel):
    __tablename__ = "room_categories"
    __table_args__ = (sa.PrimaryKeyConstraint("room_id", "category_id"),)
    room_id: so.Mapped[RoomID] = so.mapped_column(
        sa.ForeignKey(f"{Room.__tablename__}.id")
    )
    category_id: so.Mapped[CategoryID] = so.mapped_column(
        sa.ForeignKey(f"{Category.__tablename__}.id")
    )


class RoomMember(BaseModel):
    __tablename__ = "room_members"
    __table_args__ = (sa.PrimaryKeyConstraint("room_id", "user_id"),)

    room_id: so.Mapped[RoomID] = so.mapped_column(
        sa.ForeignKey(f"{Room.__tablename__}.id")
    )
    user_id: so.Mapped[UserID] = so.mapped_column(
        sa.ForeignKey(f"{User.__tablename__}.id")
    )
    role: so.Mapped[RoomMemberRole] = so.mapped_column(Enum(RoomMemberRole))
    status: so.Mapped[RoomMemberStatus] = so.mapped_column(Enum(RoomMemberStatus))
    created_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC)
    )
    updated_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC), onupdate=lambda: datetime.now(tz=UTC)
    )


class StudySession(BaseModel):
    __tablename__ = "study_sessions"

    room_id: so.Mapped[RoomID] = so.mapped_column(
        sa.ForeignKey(f"{Room.__tablename__}.id")
    )
    started_by: so.Mapped[UserID] = so.mapped_column(
        sa.ForeignKey(f"{User.__tablename__}.id")
    )
    id: so.Mapped[StudySessionID] = so.mapped_column(
        primary_key=True, autoincrement=True
    )
    ended_at: so.Mapped[datetime | None]
    started_at: so.Mapped[datetime] = so.mapped_column(
        default=lambda: datetime.now(tz=UTC)
    )
