from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from ..domain import AccountStatus, PlatformRole, UserId


class AccountModel(BaseModel):
    __tablename__ = "identity_accounts"
    __table_args__ = (
        sa.UniqueConstraint(
            "phone_number", name="uq_identity_accounts_phone_number"
        ),
    )

    id: so.Mapped[UserId] = so.mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    hashed_password: so.Mapped[str] = so.mapped_column(sa.String(255))
    pending_password_hash: so.Mapped[str | None] = so.mapped_column(sa.String(255))
    phone_number: so.Mapped[str] = so.mapped_column(sa.String(13))
    role: so.Mapped[PlatformRole | None] = so.mapped_column(sa.Enum(PlatformRole))
    status: so.Mapped[AccountStatus] = so.mapped_column(
        sa.Enum(AccountStatus),
        index=True,
    )
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    activated_at: so.Mapped[datetime | None] = so.mapped_column(default=None)


class ProfileModel(BaseModel):
    __tablename__ = "identity_profiles"
    __table_args__ = (
        sa.UniqueConstraint(
            "invitation_code", name="uq_identity_profiles_invitation_code"
        ),
    )

    user_id: so.Mapped[UserId] = so.mapped_column(
        sa.ForeignKey("identity_accounts.id", ondelete="CASCADE"),
        primary_key=True,
    )
    last_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    first_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    avatar: so.Mapped[str | None] = so.mapped_column(sa.String(100))
    education_level: so.Mapped[str | None] = so.mapped_column(sa.String(100))
    grade_level: so.Mapped[str | None] = so.mapped_column(sa.String(100))
    invitation_code: so.Mapped[str] = so.mapped_column(sa.String(12))
    invited_by_user_id: so.Mapped[UserId | None] = so.mapped_column(
        sa.ForeignKey("identity_accounts.id"), index=True
    )
