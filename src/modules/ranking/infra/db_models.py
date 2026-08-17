from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from ..domain import (
    LeaderboardKind,
    RankingMembershipStatus,
    RankingRoomStatus,
)


class RankingRoomModel(BaseModel):
    __tablename__ = "ranking_rooms"

    room_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    status: so.Mapped[RankingRoomStatus | None] = so.mapped_column(
        sa.Enum(RankingRoomStatus), index=True
    )
    created_at: so.Mapped[datetime | None]
    lifecycle_occurred_at: so.Mapped[datetime | None]
    lifecycle_event_id: so.Mapped[UUID | None]


class RankingLeaderboardModel(BaseModel):
    __tablename__ = "ranking_leaderboards"
    __table_args__ = (
        sa.UniqueConstraint(
            "room_id", "kind", name="uq_ranking_leaderboard_room_kind"
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("ranking_rooms.room_id", ondelete="CASCADE"), index=True
    )
    kind: so.Mapped[LeaderboardKind] = so.mapped_column(sa.Enum(LeaderboardKind))
    enabled: so.Mapped[bool] = so.mapped_column(server_default=sa.true())
    created_at: so.Mapped[datetime]


class RankingRoomMemberModel(BaseModel):
    __tablename__ = "ranking_room_members"
    __table_args__ = (
        sa.Index(
            "ix_ranking_members_room_status",
            "room_id",
            "status",
            "user_id",
        ),
    )

    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("ranking_rooms.room_id", ondelete="CASCADE"), primary_key=True
    )
    user_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    status: so.Mapped[RankingMembershipStatus] = so.mapped_column(
        sa.Enum(RankingMembershipStatus)
    )
    latest_joined_at: so.Mapped[datetime | None]
    membership_occurred_at: so.Mapped[datetime]
    membership_event_id: so.Mapped[UUID]


class RankingStudyContributionModel(BaseModel):
    __tablename__ = "ranking_study_contributions"
    __table_args__ = (
        sa.CheckConstraint(
            "completed_at >= started_at", name="ck_ranking_contribution_interval"
        ),
        sa.Index(
            "ix_ranking_contributions_room_completed",
            "room_id",
            "completed_at",
        ),
        sa.Index(
            "ix_ranking_contributions_room_user",
            "room_id",
            "user_id",
        ),
    )

    session_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    source_event_id: so.Mapped[UUID] = so.mapped_column(unique=True)
    room_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("ranking_rooms.room_id", ondelete="CASCADE")
    )
    user_id: so.Mapped[UUID]
    started_at: so.Mapped[datetime]
    completed_at: so.Mapped[datetime]


class RankingEventReceiptModel(BaseModel):
    __tablename__ = "ranking_event_receipts"

    event_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    consumer_name: so.Mapped[str] = so.mapped_column(
        sa.String(255), primary_key=True
    )
    processed_at: so.Mapped[datetime]
