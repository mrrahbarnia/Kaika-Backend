from datetime import date, datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel


class GamificationProfileModel(BaseModel):
    __tablename__ = "gamification_profiles"
    __table_args__ = (
        sa.CheckConstraint("total_xp_half_units >= 0", name="ck_gamification_xp_nonnegative"),
        sa.CheckConstraint("level >= 1", name="ck_gamification_level_positive"),
        sa.CheckConstraint("streak_days >= 0", name="ck_gamification_streak_nonnegative"),
        sa.CheckConstraint("frozen_days >= 0", name="ck_gamification_frozen_nonnegative"),
    )

    user_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    total_xp_half_units: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    level: so.Mapped[int]
    streak_days: so.Mapped[int]
    frozen_days: so.Mapped[int]
    last_finalized_date: so.Mapped[date]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class GamificationXPTransactionModel(BaseModel):
    __tablename__ = "gamification_xp_transactions"
    __table_args__ = (
        sa.CheckConstraint("amount_half_units > 0", name="ck_gamification_xp_amount_positive"),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    amount_half_units: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    reason: so.Mapped[str] = so.mapped_column(sa.String(64))
    source_key: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    occurred_at: so.Mapped[datetime] = so.mapped_column(index=True)


class GamificationDailyActivityModel(BaseModel):
    __tablename__ = "gamification_daily_activity"
    __table_args__ = (
        sa.CheckConstraint("studied_seconds >= 0", name="ck_gamification_daily_seconds"),
    )

    user_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    activity_date: so.Mapped[date] = so.mapped_column(primary_key=True)
    studied_seconds: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    updated_at: so.Mapped[datetime]


class GamificationAchievementModel(BaseModel):
    __tablename__ = "gamification_achievements"

    user_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    achievement_code: so.Mapped[str] = so.mapped_column(sa.String(64), primary_key=True)
    achievement_level: so.Mapped[int] = so.mapped_column(primary_key=True)
    earned_at: so.Mapped[datetime]


class GamificationRestModel(BaseModel):
    __tablename__ = "gamification_rests"
    __table_args__ = (
        sa.CheckConstraint("end_date >= start_date", name="ck_gamification_rest_dates"),
        sa.CheckConstraint("status IN ('scheduled', 'active', 'completed')", name="ck_gamification_rest_status"),
        sa.Index(
            "uq_gamification_open_rest",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status IN ('scheduled', 'active')"),
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    start_date: so.Mapped[date]
    end_date: so.Mapped[date]
    status: so.Mapped[str] = so.mapped_column(sa.String(16), index=True)
    created_at: so.Mapped[datetime]


class GamificationRecoveryModel(BaseModel):
    __tablename__ = "gamification_recoveries"
    __table_args__ = (
        sa.CheckConstraint("recoverable_streak > 0", name="ck_gamification_recoverable_streak"),
        sa.CheckConstraint("progress >= 0 AND progress <= 3", name="ck_gamification_recovery_progress"),
        sa.CheckConstraint(
            "status IN ('offered', 'active', 'completed', 'expired')",
            name="ck_gamification_recovery_status",
        ),
        sa.Index(
            "uq_gamification_open_recovery",
            "user_id",
            unique=True,
            postgresql_where=sa.text("status IN ('offered', 'active')"),
        ),
    )

    id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    user_id: so.Mapped[UUID] = so.mapped_column(index=True)
    challenge_code: so.Mapped[str] = so.mapped_column(sa.String(64))
    status: so.Mapped[str] = so.mapped_column(sa.String(16), index=True)
    recoverable_streak: so.Mapped[int]
    progress: so.Mapped[int]
    offered_at: so.Mapped[datetime]
    accept_by: so.Mapped[datetime]
    accepted_at: so.Mapped[datetime | None]
    complete_by: so.Mapped[datetime | None]
    completed_at: so.Mapped[datetime | None]


class GamificationRecoverySessionModel(BaseModel):
    __tablename__ = "gamification_recovery_sessions"

    challenge_id: so.Mapped[UUID] = so.mapped_column(
        sa.ForeignKey("gamification_recoveries.id", ondelete="CASCADE"),
        primary_key=True,
    )
    session_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    completed_at: so.Mapped[datetime]
    duration_seconds: so.Mapped[int]


class GamificationEventReceiptModel(BaseModel):
    __tablename__ = "gamification_event_receipts"

    event_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    handler_name: so.Mapped[str] = so.mapped_column(sa.String(255), primary_key=True)
    processed_at: so.Mapped[datetime]

