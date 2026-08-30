from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
import sqlalchemy.orm as so
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import AccountModel, ProfileModel


@dataclass(frozen=True, kw_only=True)
class InvitationSummaryRecord:
    invitation_code: str
    activated_invite_count: int


@dataclass(frozen=True, kw_only=True)
class StudentProfileRecord:
    user_id: domain.UserId
    first_name: str
    last_name: str


@dataclass(frozen=True, kw_only=True)
class NotificationRecipientRecord:
    user_id: domain.UserId
    role: domain.PlatformRole
    phone_number: str
    activated_at: datetime


class PostgresUserRepository:
    async def add(self, session: AsyncSession, user: domain.User) -> None:
        await session.execute(
            sa.insert(AccountModel).values(
                {
                    AccountModel.id: user.user_id,
                    AccountModel.phone_number: str(user.phone_number),
                    AccountModel.hashed_password: user.password_hash,
                    AccountModel.role: user.role,
                    AccountModel.status: user.status,
                    AccountModel.created_at: user.created_at,
                    AccountModel.updated_at: user.updated_at,
                    AccountModel.activated_at: user.activated_at,
                }
            )
        )
        await session.execute(
            sa.insert(ProfileModel).values(
                {
                    ProfileModel.user_id: user.user_id,
                    ProfileModel.first_name: user.first_name,
                    ProfileModel.last_name: user.last_name,
                    ProfileModel.invitation_code: str(user.invitation_code),
                    ProfileModel.invited_by_user_id: user.invited_by_user_id,
                }
            )
        )

    async def get_by_phone(
        self, session: AsyncSession, phone_number: domain.PhoneNumber
    ) -> domain.User | None:
        statement = (
            self._user_statement()
            .where(AccountModel.phone_number == str(phone_number))
            .limit(1)
        )
        row = (await session.execute(statement)).tuples().one_or_none()
        return self._to_domain(row) if row is not None else None

    async def get_active_student_profile_by_phone(
        self, session: AsyncSession, phone_number: domain.PhoneNumber
    ) -> StudentProfileRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(
                        AccountModel.id,
                        ProfileModel.first_name,
                        ProfileModel.last_name,
                    )
                    .select_from(AccountModel)
                    .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
                    .where(
                        AccountModel.phone_number == str(phone_number),
                        AccountModel.status == domain.AccountStatus.ACTIVE,
                        AccountModel.role == domain.PlatformRole.USER,
                    )
                    .limit(1)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        user_id, first_name, last_name = row
        return StudentProfileRecord(
            user_id=domain.UserId(user_id),
            first_name=first_name,
            last_name=last_name,
        )

    async def get_by_id(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
        db_lock: DBLock,
    ) -> domain.User | None:
        statement = self._user_statement().where(AccountModel.id == user_id).limit(1)
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout", f"{db_lock.timeout_second}s", True
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)

        row = (await session.execute(statement)).tuples().one_or_none()
        return self._to_domain(row) if row is not None else None

    async def get_active_by_invitation_code(
        self, session: AsyncSession, invitation_code: domain.InvitationCode
    ) -> domain.UserId | None:
        value = await session.scalar(
            sa.select(AccountModel.id)
            .select_from(AccountModel)
            .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
            .where(
                ProfileModel.invitation_code == str(invitation_code),
                AccountModel.status == domain.AccountStatus.ACTIVE,
            )
            .limit(1)
        )
        return domain.UserId(value) if value is not None else None

    async def get_invitation_summary(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> InvitationSummaryRecord | None:
        """
        This functions tells how many times the
        user_id verification code used.
        """
        invited_profile = so.aliased(ProfileModel)
        invited_account = so.aliased(AccountModel)

        statement = (
            sa.select(
                ProfileModel.invitation_code,
                sa.func.count(invited_account.id).label("activated_invite_count"),
            )
            .select_from(ProfileModel)
            .outerjoin(  # Left join
                invited_profile,
                invited_profile.invited_by_user_id == ProfileModel.user_id,
            )
            .outerjoin(
                invited_account,
                sa.and_(
                    invited_account.id == invited_profile.user_id,
                    invited_account.status == domain.AccountStatus.ACTIVE,
                ),
            )
            .where(ProfileModel.user_id == user_id)
            .group_by(ProfileModel.invitation_code)
        )

        row = (await session.execute(statement)).tuples().one_or_none()

        if row is None:
            return None

        invitation_code, activated_invite_count = row

        return InvitationSummaryRecord(
            invitation_code=invitation_code,
            activated_invite_count=activated_invite_count,
        )

    async def update(self, session: AsyncSession, user: domain.User) -> None:
        await session.execute(
            sa.update(AccountModel)
            .where(AccountModel.id == user.user_id)
            .values(
                {
                    AccountModel.phone_number: str(user.phone_number),
                    AccountModel.hashed_password: user.password_hash,
                    AccountModel.role: user.role,
                    AccountModel.status: user.status,
                    AccountModel.updated_at: user.updated_at,
                    AccountModel.activated_at: user.activated_at,
                }
            )
        )
        await session.execute(
            sa.update(ProfileModel)
            .where(ProfileModel.user_id == user.user_id)
            .values(
                {
                    ProfileModel.first_name: user.first_name,
                    ProfileModel.last_name: user.last_name,
                }
            )
        )

    @staticmethod
    def _user_statement() -> sa.Select[tuple[AccountModel, ProfileModel]]:
        return (
            sa.select(AccountModel, ProfileModel)
            .select_from(AccountModel)
            .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
        )

    @staticmethod
    def _to_domain(row: tuple[AccountModel, ProfileModel]) -> domain.User:
        account, profile = row
        return domain.User.rehydrate(
            user_id=domain.UserId(account.id),
            first_name=profile.first_name,
            last_name=profile.last_name,
            phone_number=domain.PhoneNumber(account.phone_number),
            password_hash=account.hashed_password,
            role=account.role,
            invitation_code=domain.InvitationCode(profile.invitation_code),
            invited_by_user_id=(
                domain.UserId(profile.invited_by_user_id)
                if profile.invited_by_user_id is not None
                else None
            ),
            status=account.status,
            activated_at=(
                account.activated_at
                if account.activated_at is not None
                else (
                    account.updated_at
                    if account.status is domain.AccountStatus.ACTIVE
                    else None
                )
            ),
            created_at=account.created_at,
            updated_at=account.updated_at,
        )


class PostgresStudentEligibilityLookup:
    async def is_active_student(self, session: AsyncSession, user_id: UUID) -> bool:
        value = await session.scalar(
            sa.select(AccountModel.id)
            .where(
                AccountModel.id == user_id,
                AccountModel.status == domain.AccountStatus.ACTIVE,
                AccountModel.role == domain.PlatformRole.USER,
            )
            .with_for_update(read=True, key_share=True)
        )
        return value is not None


class PostgresNotificationRecipientDirectory:
    async def get_active_recipient(
        self, session: AsyncSession, user_id: UUID
    ) -> NotificationRecipientRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(
                        AccountModel.id,
                        AccountModel.role,
                        AccountModel.phone_number,
                        sa.func.coalesce(
                            AccountModel.activated_at, AccountModel.updated_at
                        ).label("activated_at"),
                    )
                    .where(
                        AccountModel.id == user_id,
                        AccountModel.status == domain.AccountStatus.ACTIVE,
                    )
                    .limit(1)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None
        recipient_id, role, phone_number, activated_at = row
        return NotificationRecipientRecord(
            user_id=domain.UserId(recipient_id),
            role=role,
            phone_number=phone_number,
            activated_at=activated_at,
        )

    async def list_active_recipients(
        self,
        session: AsyncSession,
        *,
        activated_on_or_before: datetime,
        cursor: UUID | None,
        limit: int,
    ) -> tuple[NotificationRecipientRecord, ...]:
        statement = sa.select(
            AccountModel.id,
            AccountModel.role,
            AccountModel.phone_number,
            sa.func.coalesce(AccountModel.activated_at, AccountModel.updated_at).label(
                "activated_at"
            ),
        ).where(
            AccountModel.status == domain.AccountStatus.ACTIVE,
            sa.func.coalesce(AccountModel.activated_at, AccountModel.updated_at)
            <= activated_on_or_before,
        )
        if cursor is not None:
            statement = statement.where(AccountModel.id > cursor)
        rows = (
            (await session.execute(statement.order_by(AccountModel.id).limit(limit)))
            .tuples()
            .all()
        )
        return tuple(
            NotificationRecipientRecord(
                user_id=domain.UserId(user_id),
                role=role,
                phone_number=phone_number,
                activated_at=activated_at,
            )
            for user_id, role, phone_number, activated_at in rows
        )
