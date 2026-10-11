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
class ActiveStudentProfileRecord:
    user_id: domain.UserId
    first_name: str
    last_name: str
    curriculum_id: domain.CurriculumId
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class UserProfileRecord:
    user_id: domain.UserId
    avatar: str
    first_name: str
    last_name: str


@dataclass(frozen=True, kw_only=True)
class NotificationRecipientRecord:
    user_id: domain.UserId
    role: domain.PlatformRole
    phone_number: str
    activated_at: datetime


def _user_from_row(row: tuple[AccountModel, ProfileModel]) -> domain.User:
    account, profile = row
    if account.role is None:
        raise ValueError("completed identity account has no role")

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
        avatar=profile.avatar,
        curriculum_id=(
            domain.CurriculumId(profile.curriculum_id)
            if profile.curriculum_id is not None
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


def _registration_from_account(account: AccountModel) -> domain.Registration:
    return domain.Registration.rehydrate(
        user_id=domain.UserId(account.id),
        phone_number=domain.PhoneNumber(account.phone_number),
        password_hash=account.hashed_password,
        pending_password_hash=account.pending_password_hash,
        status=account.status,
        created_at=account.created_at,
        updated_at=account.updated_at,
    )


class PostgresUserRepository:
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

    async def get_active_profiles_by_ids(
        self,
        session: AsyncSession,
        user_ids: tuple[domain.UserId, ...],
    ) -> tuple[UserProfileRecord, ...]:
        rows = (
            (
                await session.execute(
                    sa.select(
                        AccountModel.id,
                        ProfileModel.avatar,
                        ProfileModel.first_name,
                        ProfileModel.last_name,
                    )
                    .select_from(AccountModel)
                    .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
                    .where(
                        AccountModel.id.in_(user_ids),
                        AccountModel.status == domain.AccountStatus.ACTIVE,
                        ProfileModel.avatar.is_not(None),
                    )
                )
            )
            .tuples()
            .all()
        )
        records: list[UserProfileRecord] = []
        for user_id, avatar, first_name, last_name in rows:
            if avatar is not None:
                records.append(
                    UserProfileRecord(
                        user_id=domain.UserId(user_id),
                        avatar=avatar,
                        first_name=first_name,
                        last_name=last_name,
                    )
                )
        return tuple(records)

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

    async def get_avatar(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> str | None:
        return await session.scalar(
            sa.select(ProfileModel.avatar)
            .where(ProfileModel.user_id == user_id)
            .limit(1)
        )

    async def get_active_student_curriculum_id(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> domain.CurriculumId | None:
        value = await session.scalar(
            sa.select(ProfileModel.curriculum_id)
            .select_from(AccountModel)
            .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
            .where(
                AccountModel.id == user_id,
                AccountModel.status == domain.AccountStatus.ACTIVE,
                AccountModel.role == domain.PlatformRole.USER,
            )
        )
        return domain.CurriculumId(value) if value is not None else None

    async def update_curriculum(self, session: AsyncSession, user: domain.User) -> bool:
        account_id = await session.scalar(
            sa.update(AccountModel)
            .where(
                AccountModel.id == user.user_id,
                AccountModel.status == domain.AccountStatus.ACTIVE,
                AccountModel.role == domain.PlatformRole.USER,
            )
            .values({AccountModel.updated_at: user.updated_at})
            .returning(AccountModel.id)
        )
        if account_id is None:
            return False
        profile_id = await session.scalar(
            sa.update(ProfileModel)
            .where(ProfileModel.user_id == user.user_id)
            .values({ProfileModel.curriculum_id: user.curriculum_id})
            .returning(ProfileModel.user_id)
        )
        return profile_id is not None

    @staticmethod
    def _user_statement() -> sa.Select[tuple[AccountModel, ProfileModel]]:
        return (
            sa.select(AccountModel, ProfileModel)
            .select_from(AccountModel)
            .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
        )

    @staticmethod
    def _to_domain(row: tuple[AccountModel, ProfileModel]) -> domain.User:
        return _user_from_row(row)


class PostgresRegistrationRepository:
    async def add(
        self, session: AsyncSession, registration: domain.Registration
    ) -> None:
        await session.execute(
            sa.insert(AccountModel).values(
                {
                    AccountModel.id: registration.user_id,
                    AccountModel.phone_number: str(registration.phone_number),
                    AccountModel.hashed_password: registration.password_hash,
                    AccountModel.pending_password_hash: registration.pending_password_hash,
                    AccountModel.role: None,
                    AccountModel.status: registration.status,
                    AccountModel.created_at: registration.created_at,
                    AccountModel.updated_at: registration.updated_at,
                    AccountModel.activated_at: None,
                }
            )
        )

    async def get_by_phone(
        self, session: AsyncSession, phone_number: domain.PhoneNumber
    ) -> domain.Registration | None:
        account = await session.scalar(
            sa.select(AccountModel)
            .where(
                sa.and_(
                    AccountModel.phone_number == str(phone_number),
                    AccountModel.role.is_(None),
                    AccountModel.status.in_(
                        (
                            domain.AccountStatus.PENDING_ACTIVATION,
                            domain.AccountStatus.PROFILE_COMPLETION_PENDING,
                        )
                    ),
                )
            )
            .limit(1)
        )
        return self._to_domain(account) if account is not None else None

    async def get_state_by_phone(
        self, session: AsyncSession, phone_number: domain.PhoneNumber
    ) -> domain.Registration | domain.User | None:
        row = (
            (
                await session.execute(
                    sa.select(AccountModel, sa.Nullable(ProfileModel))
                    .select_from(AccountModel)
                    .outerjoin(ProfileModel, AccountModel.id == ProfileModel.user_id)
                    .where(AccountModel.phone_number == str(phone_number))
                    .limit(1)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None:
            return None

        account, profile = row
        if account.role is None:
            return _registration_from_account(account)

        if profile is None:
            raise ValueError("completed identity account has no profile")

        return _user_from_row((account, profile))

    async def get_by_id(
        self, session: AsyncSession, user_id: domain.UserId
    ) -> domain.Registration | None:
        account = await session.scalar(
            sa.select(AccountModel)
            .where(
                AccountModel.id == user_id,
                AccountModel.role.is_(None),
                AccountModel.status.in_(
                    (
                        domain.AccountStatus.PENDING_ACTIVATION,
                        domain.AccountStatus.PROFILE_COMPLETION_PENDING,
                    )
                ),
            )
            .limit(1)
        )
        return self._to_domain(account) if account is not None else None

    async def update(
        self, session: AsyncSession, registration: domain.Registration
    ) -> None:
        await session.execute(
            sa.update(AccountModel)
            .where(
                sa.and_(
                    AccountModel.id == registration.user_id,
                    AccountModel.role.is_(None),
                    AccountModel.status != domain.AccountStatus.ACTIVE,
                )
            )
            .values(
                {
                    AccountModel.hashed_password: registration.password_hash,
                    AccountModel.pending_password_hash: registration.pending_password_hash,
                    AccountModel.status: registration.status,
                    AccountModel.updated_at: registration.updated_at,
                }
            )
        )

    async def complete(self, session: AsyncSession, user: domain.User) -> bool:
        completed_id = await session.scalar(
            sa.update(AccountModel)
            .where(
                AccountModel.id == user.user_id,
                AccountModel.status == domain.AccountStatus.PROFILE_COMPLETION_PENDING,
            )
            .values(
                {
                    AccountModel.hashed_password: user.password_hash,
                    AccountModel.pending_password_hash: None,
                    AccountModel.role: user.role,
                    AccountModel.status: user.status,
                    AccountModel.updated_at: user.updated_at,
                    AccountModel.activated_at: user.activated_at,
                }
            )
            .returning(AccountModel.id)
        )
        if completed_id is None:
            return False
        await session.execute(
            sa.insert(ProfileModel).values(
                {
                    ProfileModel.user_id: user.user_id,
                    ProfileModel.first_name: user.first_name,
                    ProfileModel.last_name: user.last_name,
                    ProfileModel.avatar: user.avatar,
                    ProfileModel.curriculum_id: user.curriculum_id,
                    ProfileModel.invitation_code: str(user.invitation_code),
                    ProfileModel.invited_by_user_id: user.invited_by_user_id,
                }
            )
        )
        return True

    @staticmethod
    def _to_domain(account: AccountModel) -> domain.Registration:
        return _registration_from_account(account)


class PostgresActiveStudentProfileLookup:
    async def get_active_student_profile(
        self, session: AsyncSession, user_id: UUID
    ) -> ActiveStudentProfileRecord | None:
        row = (
            (
                await session.execute(
                    sa.select(
                        AccountModel.id,
                        ProfileModel.first_name,
                        ProfileModel.last_name,
                        ProfileModel.curriculum_id,
                        AccountModel.updated_at,
                    )
                    .select_from(AccountModel)
                    .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
                    .where(
                        AccountModel.id == user_id,
                        AccountModel.status == domain.AccountStatus.ACTIVE,
                        AccountModel.role == domain.PlatformRole.USER,
                        ProfileModel.curriculum_id.is_not(None),
                    )
                    .with_for_update(read=True)
                )
            )
            .tuples()
            .one_or_none()
        )
        if row is None or row[3] is None:
            return None

        return ActiveStudentProfileRecord(
            user_id=domain.UserId(row[0]),
            first_name=row[1],
            last_name=row[2],
            curriculum_id=domain.CurriculumId(row[3]),
            updated_at=row[4],
        )


class PostgresCounselorInvitationRecipientLookup:
    async def is_eligible_recipient(self, session: AsyncSession, user_id: UUID) -> bool:
        account_id = await session.scalar(
            sa.select(AccountModel.id)
            .where(
                AccountModel.id == user_id,
                AccountModel.status == domain.AccountStatus.ACTIVE,
                AccountModel.role.in_(
                    (
                        domain.PlatformRole.COUNSELOR,
                        domain.PlatformRole.ADMIN,
                    )
                ),
            )
            .with_for_update(read=True)
        )
        return account_id is not None


class PostgresStudentCurriculumLookup:
    async def get_active_student_curriculum_id(
        self, session: AsyncSession, user_id: UUID
    ) -> UUID | None:
        value = await session.scalar(
            sa.select(ProfileModel.curriculum_id)
            .select_from(AccountModel)
            .join(ProfileModel, AccountModel.id == ProfileModel.user_id)
            .where(
                AccountModel.id == user_id,
                AccountModel.status == domain.AccountStatus.ACTIVE,
                AccountModel.role == domain.PlatformRole.USER,
            )
            .with_for_update(read=True, key_share=True)
        )
        return UUID(str(value)) if value is not None else None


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
        if role is None:
            raise ValueError("active identity account has no role")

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
                role=self._active_role(role),
                phone_number=phone_number,
                activated_at=activated_at,
            )
            for user_id, role, phone_number, activated_at in rows
        )

    @staticmethod
    def _active_role(role: domain.PlatformRole | None) -> domain.PlatformRole:
        if role is None:
            raise ValueError("active identity account has no role")
        return role
