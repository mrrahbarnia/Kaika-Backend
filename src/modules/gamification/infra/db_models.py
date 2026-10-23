from datetime import date, datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from ..domain import (
    AchievementCode,
    ActivitySourceCode,
    # [v2] RecoveryChallengeCode,
    # [v2] RecoveryChallengeId,
    # [v2] RecoveryStatus,
    # [v2] RestId,
    # [v2] RestStatus,
    GamificationRole,
    SessionId,
    StreakDayStatus,
    UserId,
    XPTransactionId,
)


class GamificationProfileModel(BaseModel):
    __tablename__ = "gamification_profiles"
    __table_args__ = (
        sa.CheckConstraint(
            "total_xp_half_units >= 0", name="ck_gamification_xp_nonnegative"
        ),
        sa.CheckConstraint("level >= 1", name="ck_gamification_level_positive"),
        sa.CheckConstraint(
            "activated_invite_count >= 0",
            name="ck_gamification_invite_count_nonnegative",
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    role: so.Mapped[GamificationRole] = so.mapped_column(
        sa.Enum(GamificationRole)
    )
    total_xp_half_units: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    level: so.Mapped[int]
    activated_invite_count: so.Mapped[int]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]


class GamificationStudentProfileModel(BaseModel):
    __tablename__ = "gamification_student_profiles"
    __table_args__ = (
        sa.CheckConstraint(
            "streak_days >= 0", name="ck_gamification_student_streak_nonnegative"
        ),
        sa.CheckConstraint(
            "longest_streak_days >= 0",
            name="ck_gamification_student_longest_streak_nonnegative",
        ),
        sa.CheckConstraint(
            "longest_streak_days >= streak_days",
            name="ck_gamification_student_longest_streak_ge_current",
        ),
        sa.CheckConstraint(
            "frozen_days >= 0", name="ck_gamification_student_frozen_nonnegative"
        ),
        sa.CheckConstraint(
            "last_reconciled_date >= last_finalized_date",
            name="ck_gamification_student_reconciliation_order",
        ),
        sa.CheckConstraint(
            "total_study_seconds >= 0",
            name="ck_gamification_student_total_study_seconds_nonnegative",
        ),
        sa.Index(
            "ix_gamification_student_profiles_finalization",
            "last_finalized_date",
            "user_id",
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    streak_days: so.Mapped[int]
    longest_streak_days: so.Mapped[int] = so.mapped_column(sa.Integer)
    frozen_days: so.Mapped[int]
    last_finalized_date: so.Mapped[date]
    last_reconciled_date: so.Mapped[date]
    total_study_seconds: so.Mapped[int] = so.mapped_column(
        sa.BigInteger, default=0, server_default="0"
    )


class GamificationCounselorProfileModel(BaseModel):
    __tablename__ = "gamification_counselor_profiles"
    __table_args__ = (
        sa.CheckConstraint(
            "current_student_count >= 0",
            name="ck_gamification_counselor_current_students_nonnegative",
        ),
        sa.CheckConstraint(
            "peak_student_count >= 0",
            name="ck_gamification_counselor_peak_students_nonnegative",
        ),
        sa.CheckConstraint(
            "peak_student_count >= current_student_count",
            name="ck_gamification_counselor_peak_ge_current",
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="CASCADE"),
        primary_key=True,
    )
    current_student_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)
    peak_student_count: so.Mapped[int] = so.mapped_column(sa.Integer, default=0)



class GamificationXPTransactionModel(BaseModel):
    __tablename__ = "gamification_xp_transactions"
    __table_args__ = (
        sa.CheckConstraint(
            "amount_half_units > 0", name="ck_gamification_xp_amount_positive"
        ),
    )

    id: so.Mapped[XPTransactionId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
        index=True,
    )
    amount_half_units: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    reason: so.Mapped[str] = so.mapped_column(sa.String(64))
    source_key: so.Mapped[str] = so.mapped_column(sa.String(255), unique=True)
    occurred_at: so.Mapped[datetime] = so.mapped_column(index=True)


class GamificationDailyActivityModel(BaseModel):
    __tablename__ = "gamification_daily_activity"
    __table_args__ = (
        sa.CheckConstraint(
            "studied_seconds >= 0", name="ck_gamification_daily_seconds"
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    activity_date: so.Mapped[date] = so.mapped_column(primary_key=True)
    studied_seconds: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    updated_at: so.Mapped[datetime]


class GamificationStudySessionModel(BaseModel):
    __tablename__ = "gamification_study_sessions"

    session_id: so.Mapped[SessionId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
        index=True,
    )
    source_event_id: so.Mapped[UUID] = so.mapped_column(unique=True)
    started_at: so.Mapped[datetime]
    completed_at: so.Mapped[datetime]


class GamificationStreakDayDecisionModel(BaseModel):
    __tablename__ = "gamification_streak_day_decisions"
    __table_args__ = (
        sa.CheckConstraint(
            "(source_code IS NULL AND source_key IS NULL AND qualified_at IS NULL) "
            "OR (source_code IS NOT NULL AND source_key IS NOT NULL "
            "AND qualified_at IS NOT NULL)",
            name="ck_gamification_streak_day_source",
        ),
        sa.CheckConstraint(
            "(status = 'QUALIFIED_PENDING' AND resolved_at IS NULL "
            "AND qualified_at IS NOT NULL) OR "
            "(status <> 'QUALIFIED_PENDING' AND resolved_at IS NOT NULL)",
            name="ck_gamification_streak_day_resolution",
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    activity_date: so.Mapped[date] = so.mapped_column(primary_key=True)
    status: so.Mapped[StreakDayStatus] = so.mapped_column(sa.Enum(StreakDayStatus))
    source_code: so.Mapped[ActivitySourceCode | None] = so.mapped_column(sa.String(64))
    source_key: so.Mapped[str | None] = so.mapped_column(sa.String(255))
    qualified_at: so.Mapped[datetime | None]
    resolved_at: so.Mapped[datetime | None]
    finalized_at: so.Mapped[datetime | None]


class GamificationAchievementModel(BaseModel):
    __tablename__ = "gamification_achievements"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["role", "achievement_code", "achievement_level"],
            [
                "gamification_achievement_definitions.role",
                "gamification_achievement_definitions.achievement_code",
                "gamification_achievement_definitions.level",
            ],
            name="fk_gamification_achievement_definition",
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    role: so.Mapped[GamificationRole] = so.mapped_column(
        sa.Enum(GamificationRole)
    )
    achievement_code: so.Mapped[AchievementCode] = so.mapped_column(
        sa.Enum(AchievementCode),
        primary_key=True,
    )
    achievement_level: so.Mapped[int] = so.mapped_column(primary_key=True)
    earned_at: so.Mapped[datetime]


class GamificationAchievementDefinitionModel(BaseModel):
    __tablename__ = "gamification_achievement_definitions"
    __table_args__ = (
        sa.CheckConstraint("level > 0", name="ck_achievement_definition_level"),
        sa.CheckConstraint(
            "required_progress > 0", name="ck_achievement_definition_progress"
        ),
        sa.CheckConstraint(
            "reward_xp >= 0 AND reward_frozen_days >= 0",
            name="ck_achievement_definition_rewards",
        ),
    )

    role: so.Mapped[GamificationRole] = so.mapped_column(
        sa.Enum(GamificationRole), primary_key=True
    )
    achievement_code: so.Mapped[AchievementCode] = so.mapped_column(
        sa.Enum(AchievementCode), primary_key=True
    )
    level: so.Mapped[int] = so.mapped_column(primary_key=True)
    required_progress: so.Mapped[int]
    reward_xp: so.Mapped[int]
    reward_frozen_days: so.Mapped[int]
    enabled: so.Mapped[bool]


class GamificationCounselorStudentModel(BaseModel):
    __tablename__ = "gamification_counselor_students"

    counselor_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
        primary_key=True,
    )
    student_id: so.Mapped[UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    source_event_id: so.Mapped[UUID] = so.mapped_column(unique=True)
    assigned_at: so.Mapped[datetime]
    is_active: so.Mapped[bool] = so.mapped_column(sa.Boolean, default=True)
    disconnected_at: so.Mapped[datetime | None] = so.mapped_column(
        sa.DateTime(timezone=True), nullable=True, default=None
    )



class GamificationActivatedReferralModel(BaseModel):
    __tablename__ = "gamification_activated_referrals"

    invitee_user_id: so.Mapped[UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    inviter_user_id: so.Mapped[UserId] = so.mapped_column(
        sa.Uuid(as_uuid=True), index=True
    )
    source_event_id: so.Mapped[UUID] = so.mapped_column(unique=True)
    activated_at: so.Mapped[datetime]


# [v2] Rest & Recovery for streak - disabled for MVP
# class GamificationRestModel(BaseModel):
#     __tablename__ = "gamification_rests"
#     __table_args__ = (
#         sa.CheckConstraint("end_date >= start_date", name="ck_gamification_rest_dates"),
#         sa.Index(
#             "uq_gamification_open_rest",
#             "user_id",
#             unique=True,
#             postgresql_where=sa.text("status IN ('SCHEDULED', 'ACTIVE')"),
#         ),
#     )
#
#     id: so.Mapped[RestId] = so.mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
#     user_id: so.Mapped[UserId] = so.mapped_column(
#         sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
#         index=True,
#     )
#     start_date: so.Mapped[date]
#     end_date: so.Mapped[date]
#     status: so.Mapped[RestStatus] = so.mapped_column(sa.Enum(RestStatus), index=True)
#     created_at: so.Mapped[datetime]
#
#
# class GamificationRecoveryModel(BaseModel):
#     __tablename__ = "gamification_recoveries"
#     __table_args__ = (
#         sa.CheckConstraint(
#             "recoverable_streak > 0", name="ck_gamification_recoverable_streak"
#         ),
#         sa.CheckConstraint(
#             "progress >= 0 AND progress <= 3", name="ck_gamification_recovery_progress"
#         ),
#         sa.Index(
#             "uq_gamification_open_recovery",
#             "user_id",
#             unique=True,
#             postgresql_where=sa.text("status IN ('OFFERED', 'ACTIVE')"),
#         ),
#     )
#
#     id: so.Mapped[RecoveryChallengeId] = so.mapped_column(
#         sa.Uuid(as_uuid=True), primary_key=True
#     )
#     user_id: so.Mapped[UserId] = so.mapped_column(
#         sa.ForeignKey("gamification_profiles.user_id", ondelete="RESTRICT"),
#         index=True,
#     )
#     challenge_code: so.Mapped[RecoveryChallengeCode] = so.mapped_column(
#         sa.Enum(RecoveryChallengeCode)
#     )
#     status: so.Mapped[RecoveryStatus] = so.mapped_column(
#         sa.Enum(RecoveryStatus), index=True
#     )
#     recoverable_streak: so.Mapped[int]
#     progress: so.Mapped[int]
#     offered_at: so.Mapped[datetime]
#     acceptance_deadline: so.Mapped[datetime]
#     accepted_at: so.Mapped[datetime | None]
#     completion_deadline: so.Mapped[datetime | None]
#     completed_at: so.Mapped[datetime | None]
#
#
# class GamificationRecoverySessionModel(BaseModel):
#     __tablename__ = "gamification_recovery_sessions"
#
#     challenge_id: so.Mapped[RecoveryChallengeId] = so.mapped_column(
#         sa.ForeignKey("gamification_recoveries.id", ondelete="CASCADE"),
#         primary_key=True,
#     )
#     session_id: so.Mapped[SessionId] = so.mapped_column(
#         sa.Uuid(as_uuid=True), primary_key=True
#     )
#     completed_at: so.Mapped[datetime]
#     duration_seconds: so.Mapped[int]


class GamificationEventReceiptModel(BaseModel):
    __tablename__ = "gamification_event_receipts"

    event_id: so.Mapped[UUID] = so.mapped_column(primary_key=True)
    handler_name: so.Mapped[str] = so.mapped_column(sa.String(255), primary_key=True)
    processed_at: so.Mapped[datetime]
