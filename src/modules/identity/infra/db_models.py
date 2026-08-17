from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from ..domain import AccountStatus, PlatformRole, UserId


class UserModel(BaseModel):
    __tablename__ = "users"

    id: so.Mapped[UserId] = so.mapped_column(sa.Uuid(as_uuid=True), primary_key=True)
    hashed_password: so.Mapped[str] = so.mapped_column(sa.String(255))
    phone_number: so.Mapped[str] = so.mapped_column(sa.String(13), unique=True)
    last_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    first_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    role: so.Mapped[PlatformRole] = so.mapped_column(sa.Enum(PlatformRole))
    status: so.Mapped[AccountStatus] = so.mapped_column(
        sa.Enum(AccountStatus),
        index=True,
    )
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
