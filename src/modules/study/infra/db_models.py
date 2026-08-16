from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel


class StudyRoomModel(BaseModel):
    __tablename__ = "study_rooms"
    __table_args__ = (
        sa.CheckConstraint("capacity > 0", name="ck_study_rooms_capacity_positive"),
        sa.CheckConstraint(
            "visibility IN ('visible', 'hidden')",
            name="ck_study_rooms_visibility",
        ),
        sa.CheckConstraint(
            "join_policy IN ('open', 'approval_required')",
            name="ck_study_rooms_join_policy",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'archived', 'soft_deleted')",
            name="ck_study_rooms_status",
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    owner_id: so.Mapped[UUID] = so.mapped_column(index=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    description: so.Mapped[str] = so.mapped_column(sa.Text())
    visibility: so.Mapped[str] = so.mapped_column(sa.String(32), index=True)
    join_policy: so.Mapped[str] = so.mapped_column(sa.String(32), index=True)
    capacity: so.Mapped[int]
    invitation_code: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    status: so.Mapped[str] = so.mapped_column(sa.String(32), index=True)
    created_at: so.Mapped[datetime]
    closes_at: so.Mapped[datetime | None]
    archived_at: so.Mapped[datetime | None]
    deleted_at: so.Mapped[datetime | None]
    deleted_by: so.Mapped[UUID | None]


class StudyRoomCategoryModel(BaseModel):
    __tablename__ = "study_room_categories"

    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("study_rooms.id", ondelete="CASCADE"), primary_key=True
    )
    category_id: so.Mapped[UUID] = so.mapped_column(primary_key=True, index=True)


class RoomMembershipModel(BaseModel):
    __tablename__ = "study_room_memberships"
    __table_args__ = (
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'member')",
            name="ck_study_membership_role",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'left')",
            name="ck_study_membership_status",
        ),
        sa.CheckConstraint(
            "(status = 'active' AND left_at IS NULL) OR "
            "(status = 'left' AND left_at IS NOT NULL)",
            name="ck_study_membership_lifecycle",
        ),
        sa.Index(
            "uq_study_active_membership",
            "room_id",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'active'"),
        ),
    )

    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("study_rooms.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: so.Mapped[UUID] = so.mapped_column(primary_key=True, index=True)
    joined_at: so.Mapped[datetime] = so.mapped_column(primary_key=True)
    role: so.Mapped[str] = so.mapped_column(sa.String(16))
    status: so.Mapped[str] = so.mapped_column(sa.String(16), index=True)
    left_at: so.Mapped[datetime | None]


class RoomJoinRequestModel(BaseModel):
    __tablename__ = "study_room_join_requests"
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected')",
            name="ck_study_join_request_status",
        ),
        sa.CheckConstraint(
            "(status = 'pending' AND decided_at IS NULL AND decided_by IS NULL) OR "
            "(status <> 'pending' AND decided_at IS NOT NULL AND decided_by IS NOT NULL)",
            name="ck_study_join_request_lifecycle",
        ),
        sa.Index(
            "uq_study_pending_join_request",
            "room_id",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'pending'"),
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("study_rooms.id", ondelete="CASCADE"), index=True
    )
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    requested_at: so.Mapped[datetime]
    status: so.Mapped[str] = so.mapped_column(sa.String(16), index=True)
    decided_at: so.Mapped[datetime | None]
    decided_by: so.Mapped[UUID | None]


class StudySessionModel(BaseModel):
    __tablename__ = "study_sessions_v2"
    __table_args__ = (
        sa.CheckConstraint(
            "status IN ('active', 'completed')", name="ck_study_session_status"
        ),
        sa.CheckConstraint(
            "(status = 'active' AND completed_at IS NULL) OR "
            "(status = 'completed' AND completed_at IS NOT NULL)",
            name="ck_study_session_lifecycle",
        ),
        sa.Index(
            "uq_study_active_session_per_user",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'active'"),
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("study_rooms.id", ondelete="RESTRICT"), index=True
    )
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    started_at: so.Mapped[datetime] = so.mapped_column(index=True)
    status: so.Mapped[str] = so.mapped_column(sa.String(16), index=True)
    completed_at: so.Mapped[datetime | None]


class RoomProgressionModel(BaseModel):
    __tablename__ = "study_room_progressions"
    __table_args__ = (
        sa.CheckConstraint("current_level >= 1", name="ck_study_progression_level"),
        sa.CheckConstraint(
            "total_contribution_xp >= 0", name="ck_study_progression_xp"
        ),
    )

    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("study_rooms.id", ondelete="CASCADE"), primary_key=True
    )
    current_level: so.Mapped[int]
    total_contribution_xp: so.Mapped[int]


class RoomLevelRequirementModel(BaseModel):
    __tablename__ = "study_room_level_requirements"
    __table_args__ = (
        sa.CheckConstraint("level >= 1", name="ck_study_level_requirement_level"),
    )

    level: so.Mapped[int] = so.mapped_column(primary_key=True)


class RoomLevelCriterionModel(BaseModel):
    __tablename__ = "study_room_level_criteria"
    __table_args__ = (
        sa.CheckConstraint("threshold >= 0", name="ck_study_level_criterion_threshold"),
    )

    level: so.Mapped[int] = so.mapped_column(
        sa.ForeignKey("study_room_level_requirements.level", ondelete="CASCADE"),
        primary_key=True,
    )
    metric: so.Mapped[str] = so.mapped_column(sa.String(64), primary_key=True)
    threshold: so.Mapped[int]


class RoomContributionModel(BaseModel):
    __tablename__ = "study_room_contributions"
    __table_args__ = (
        sa.CheckConstraint("amount > 0", name="ck_study_contribution_amount"),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("study_rooms.id", ondelete="RESTRICT"), index=True
    )
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    xp_transaction_id: so.Mapped[UUID] = so.mapped_column(unique=True)
    amount: so.Mapped[int]
    occurred_at: so.Mapped[datetime] = so.mapped_column(index=True)


class XPGrantReceiptModel(BaseModel):
    __tablename__ = "study_xp_grant_receipts"

    event_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    xp_transaction_id: so.Mapped[UUID] = so.mapped_column(unique=True)
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    processed_at: so.Mapped[datetime]
    room_id: so.Mapped[UUID | None]
    contribution_id: so.Mapped[UUID | None]
