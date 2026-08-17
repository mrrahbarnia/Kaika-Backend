from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from ..domain import (
    JoinRequestStatus,
    MembershipRole,
    MembershipStatus,
    RoomJoinPolicy,
    RoomStatus,
    RoomVisibility,
    StudySessionStatus,
)


class StudyRoomModel(BaseModel):
    __tablename__ = "study_rooms"
    __table_args__ = (
        sa.CheckConstraint(
            "capacity IS NULL OR capacity > 0",
            name="ck_study_rooms_capacity_positive",
        ),
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND archived_at IS NULL AND deleted_at IS NULL "
            "AND deleted_by IS NULL) OR "
            "(status = 'ARCHIVED' AND archived_at IS NOT NULL "
            "AND deleted_at IS NULL AND deleted_by IS NULL) OR "
            "(status = 'SOFT_DELETED' AND deleted_at IS NOT NULL "
            "AND deleted_by IS NOT NULL)",
            name="ck_study_rooms_lifecycle",
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    owner_id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True), index=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    description: so.Mapped[str] = so.mapped_column(sa.Text())
    visibility: so.Mapped[RoomVisibility] = so.mapped_column(
        sa.Enum(RoomVisibility),
        index=True,
    )
    join_policy: so.Mapped[RoomJoinPolicy] = so.mapped_column(
        sa.Enum(RoomJoinPolicy),
        index=True,
    )
    capacity: so.Mapped[int | None]  # Capacity is optional
    invitation_code: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    status: so.Mapped[RoomStatus] = so.mapped_column(
        sa.Enum(RoomStatus),
        index=True,
    )
    created_at: so.Mapped[datetime]
    closes_at: so.Mapped[datetime | None]
    archived_at: so.Mapped[datetime | None]
    deleted_at: so.Mapped[datetime | None]
    deleted_by: so.Mapped[UUID | None]


class StudyRoomCategoryModel(BaseModel):
    __tablename__ = "study_room_categories"

    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudyRoomModel.__tablename__}.id", ondelete="CASCADE"),
        primary_key=True,
    )
    category_id: so.Mapped[UUID] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, index=True
    )


class RoomMembershipModel(BaseModel):
    __tablename__ = "study_room_memberships"
    __table_args__ = (
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND left_at IS NULL) OR "
            "(status = 'LEFT' AND left_at IS NOT NULL)",
            name="ck_study_membership_lifecycle",
        ),
        sa.Index(
            "uq_study_active_membership",
            "room_id",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
    )

    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudyRoomModel.__tablename__}.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: so.Mapped[UUID] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True, index=True
    )
    joined_at: so.Mapped[datetime] = so.mapped_column(primary_key=True)
    role: so.Mapped[MembershipRole] = so.mapped_column(sa.Enum(MembershipRole))
    status: so.Mapped[MembershipStatus] = so.mapped_column(
        sa.Enum(MembershipStatus),
        index=True,
    )
    left_at: so.Mapped[datetime | None]


class RoomJoinRequestModel(BaseModel):
    __tablename__ = "study_room_join_requests"
    __table_args__ = (
        sa.CheckConstraint(
            "(status = 'PENDING' AND decided_at IS NULL AND decided_by IS NULL) OR "
            "(status <> 'PENDING' AND decided_at IS NOT NULL AND decided_by IS NOT NULL)",
            name="ck_study_join_request_lifecycle",
        ),
        sa.Index(
            "uq_study_pending_join_request",
            "room_id",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudyRoomModel.__tablename__}.id", ondelete="CASCADE"),
        index=True,
    )
    user_id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True), index=True)
    requested_at: so.Mapped[datetime]
    status: so.Mapped[JoinRequestStatus] = so.mapped_column(
        sa.Enum(JoinRequestStatus),
        index=True,
    )
    decided_at: so.Mapped[datetime | None]
    decided_by: so.Mapped[UUID | None] = so.mapped_column(sa.Uuid(as_uuid=True))


class StudySessionModel(BaseModel):
    __tablename__ = "study_sessions_v2"
    __table_args__ = (
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND completed_at IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL)",
            name="ck_study_session_lifecycle",
        ),
        sa.Index(
            "uq_study_active_session_per_user",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_rooms.id", ondelete="RESTRICT"),
        index=True,
    )
    user_id: so.Mapped[UUID] = so.mapped_column(sa.Uuid(as_uuid=True), index=True)
    started_at: so.Mapped[datetime] = so.mapped_column(index=True)
    status: so.Mapped[StudySessionStatus] = so.mapped_column(
        sa.Enum(StudySessionStatus),
        index=True,
    )
    completed_at: so.Mapped[datetime | None]
