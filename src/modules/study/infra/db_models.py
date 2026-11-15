from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from .. import domain


class StudyRoomModel(BaseModel):
    __tablename__ = "study_rooms"
    __table_args__ = (
        sa.CheckConstraint(
            "capacity IS NULL OR capacity > 0",
            name="ck_study_rooms_capacity_positive",
        ),
        sa.CheckConstraint(
            "member_count >= 0 AND (capacity IS NULL OR member_count <= capacity)",
            name="ck_study_rooms_member_count",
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
        sa.CheckConstraint(
            "configuration_version > 0",
            name="ck_study_rooms_configuration_version_positive",
        ),
        sa.Index(
            "ix_study_rooms_discovery",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
            postgresql_where=sa.text("status = 'ACTIVE' AND visibility = 'VISIBLE'"),
        ),
        sa.Index(
            "ix_study_rooms_discovery_member_count",
            sa.text("member_count DESC"),
            sa.text("created_at DESC"),
            sa.text("id DESC"),
            postgresql_where=sa.text("status = 'ACTIVE' AND visibility = 'VISIBLE'"),
        ),
        sa.Index(
            "ix_study_rooms_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )

    id: so.Mapped[domain.RoomId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    owner_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        index=True,
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    image: so.Mapped[str] = so.mapped_column(sa.String(255))
    description: so.Mapped[str | None] = so.mapped_column(sa.Text())
    visibility: so.Mapped[domain.RoomVisibility] = so.mapped_column(
        sa.Enum(domain.RoomVisibility),
        index=True,
    )
    join_policy: so.Mapped[domain.RoomJoinPolicy] = so.mapped_column(
        sa.Enum(domain.RoomJoinPolicy),
        index=True,
    )
    capacity: so.Mapped[int | None]
    member_count: so.Mapped[int] = so.mapped_column(server_default=sa.text("1"))
    invitation_code: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    status: so.Mapped[domain.RoomStatus] = so.mapped_column(
        sa.Enum(domain.RoomStatus),
        index=True,
    )
    created_at: so.Mapped[datetime]
    archived_at: so.Mapped[datetime | None]
    deleted_at: so.Mapped[datetime | None]
    deleted_by: so.Mapped[domain.UserId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    configuration_version: so.Mapped[int]


class StudyRoomConfigurationHistoryModel(BaseModel):
    __tablename__ = "study_room_configuration_history"
    __table_args__ = (
        sa.CheckConstraint(
            "revision > 0",
            name="ck_study_room_configuration_history_revision_positive",
        ),
        sa.CheckConstraint(
            "capacity IS NULL OR capacity > 0",
            name="ck_study_room_configuration_history_capacity_positive",
        ),
    )

    room_id: so.Mapped[domain.RoomId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudyRoomModel.__tablename__}.id", ondelete="CASCADE"),
        primary_key=True,
    )
    revision: so.Mapped[int] = so.mapped_column(primary_key=True)
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    image: so.Mapped[str] = so.mapped_column(sa.String(255))
    description: so.Mapped[str | None] = so.mapped_column(sa.Text())
    visibility: so.Mapped[domain.RoomVisibility] = so.mapped_column(
        sa.Enum(domain.RoomVisibility)
    )
    join_policy: so.Mapped[domain.RoomJoinPolicy] = so.mapped_column(
        sa.Enum(domain.RoomJoinPolicy)
    )
    capacity: so.Mapped[int | None]
    changed_by: so.Mapped[domain.UserId] = so.mapped_column(sa.Uuid(as_uuid=True))
    changed_at: so.Mapped[datetime]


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
        sa.Index(
            "ix_study_active_membership_page",
            "room_id",
            "joined_at",
            "user_id",
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
        sa.Index(
            "ix_study_active_membership_user_room",
            "user_id",
            "room_id",
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
    )

    room_id: so.Mapped[domain.RoomId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudyRoomModel.__tablename__}.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        primary_key=True,
        index=True,
    )
    joined_at: so.Mapped[datetime] = so.mapped_column(primary_key=True)
    role: so.Mapped[domain.MembershipRole] = so.mapped_column(
        sa.Enum(domain.MembershipRole)
    )
    status: so.Mapped[domain.MembershipStatus] = so.mapped_column(
        sa.Enum(domain.MembershipStatus),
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
        sa.Index(
            "ix_study_pending_request_page",
            "room_id",
            "requested_at",
            "id",
            postgresql_where=sa.text("status = 'PENDING'"),
        ),
    )

    id: so.Mapped[domain.JoinRequestId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    room_id: so.Mapped[domain.RoomId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudyRoomModel.__tablename__}.id", ondelete="CASCADE"),
        index=True,
    )
    user_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        index=True,
    )
    requested_at: so.Mapped[datetime]
    status: so.Mapped[domain.JoinRequestStatus] = so.mapped_column(
        sa.Enum(domain.JoinRequestStatus),
        index=True,
    )
    decided_at: so.Mapped[datetime | None]
    decided_by: so.Mapped[domain.UserId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )


class StudySessionModel(BaseModel):
    __tablename__ = "study_sessions_v2"
    __table_args__ = (
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND completed_at IS NULL AND staled_at IS NULL) OR "
            "(status = 'COMPLETED' AND completed_at IS NOT NULL AND staled_at IS NULL) OR "
            "(status = 'STALE' AND completed_at IS NULL AND staled_at IS NOT NULL)",
            name="ck_study_session_lifecycle",
        ),
        sa.CheckConstraint(
            "(mode = 'TIMER' AND planned_duration_minutes IS NOT NULL "
            "AND planned_duration_minutes > 0) OR "
            "(mode = 'OPEN_ENDED' AND planned_duration_minutes IS NULL)",
            name="ck_study_session_timing",
        ),
        sa.CheckConstraint(
            "(catalog_id IS NOT NULL AND plan_block_id IS NULL) OR "
            "(catalog_id IS NULL AND plan_block_id IS NOT NULL)",
            name="ck_study_session_source",
        ),
        sa.Index(
            "uq_study_active_session_per_user",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
        sa.Index(
            "ix_study_user_session_page",
            "user_id",
            sa.text("started_at DESC"),
            sa.text("id DESC"),
        ),
        sa.Index(
            "ix_study_completed_planned_block_duration",
            "user_id",
            "plan_block_id",
            postgresql_where=sa.text(
                "status = 'COMPLETED' AND plan_block_id IS NOT NULL"
            ),
        ),
        sa.Index(
            "ix_study_active_session_room_user",
            "room_id",
            "user_id",
            postgresql_where=sa.text("status = 'ACTIVE'"),
        ),
        sa.Index(
            "ix_study_sessions_completed_stats",
            "user_id",
            "started_at",
            postgresql_include=["completed_at"],
            postgresql_where=sa.text("status = 'COMPLETED'"),
        ),
    )

    id: so.Mapped[domain.SessionId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    room_id: so.Mapped[domain.RoomId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("study_rooms.id", ondelete="RESTRICT"),
        index=True,
    )
    user_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        index=True,
    )
    catalog_id: so.Mapped[domain.CatalogId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True)
    )
    plan_block_id: so.Mapped[domain.PlanBlockId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
    )
    started_at: so.Mapped[datetime] = so.mapped_column(index=True)
    mode: so.Mapped[domain.StudySessionMode] = so.mapped_column(
        sa.Enum(domain.StudySessionMode)
    )
    planned_duration_minutes: so.Mapped[int | None]
    status: so.Mapped[domain.StudySessionStatus] = so.mapped_column(
        sa.Enum(domain.StudySessionStatus),
        index=True,
    )
    completed_at: so.Mapped[datetime | None]
    staled_at: so.Mapped[datetime | None]


class StudySessionReflectionModel(BaseModel):
    __tablename__ = "study_session_reflections"
    __table_args__ = (
        sa.CheckConstraint(
            "(answer_key IS NULL AND answered_at IS NULL) OR "
            "(answer_key IS NOT NULL AND answered_at IS NOT NULL)",
            name="ck_study_session_reflection_answer_lifecycle",
        ),
        sa.CheckConstraint(
            "(lesson_key = 'other' AND custom_lesson IS NOT NULL) OR "
            "(lesson_key <> 'other' AND custom_lesson IS NULL)",
            name="ck_study_session_reflection_custom_lesson",
        ),
        sa.Index(
            "ix_study_reflection_question_balance",
            "user_id",
            "lesson_context",
            "question_key",
        ),
    )

    id: so.Mapped[domain.ReflectionId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    session_id: so.Mapped[domain.SessionId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(f"{StudySessionModel.__tablename__}.id", ondelete="CASCADE"),
        unique=True,
    )
    user_id: so.Mapped[domain.UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
    )
    lesson_key: so.Mapped[str] = so.mapped_column(sa.String(64))
    lesson_context: so.Mapped[str] = so.mapped_column(sa.String(320))
    custom_lesson: so.Mapped[str | None] = so.mapped_column(sa.String(255))
    question_key: so.Mapped[str] = so.mapped_column(sa.String(64))
    answer_key: so.Mapped[str | None] = so.mapped_column(sa.String(100))
    created_at: so.Mapped[datetime]
    answered_at: so.Mapped[datetime | None]


class StudySessionReflectionSubjectModel(BaseModel):
    __tablename__ = "study_session_reflection_subjects"

    reflection_id: so.Mapped[domain.ReflectionId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey(
            f"{StudySessionReflectionModel.__tablename__}.id", ondelete="CASCADE"
        ),
        primary_key=True,
    )
    subject_key: so.Mapped[str] = so.mapped_column(sa.String(64), primary_key=True)
