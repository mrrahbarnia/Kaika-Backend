import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import UserModel


class PostgresUserRepository:
    async def add(self, session: AsyncSession, user: domain.User) -> None:
        statement = sa.insert(UserModel).values(
            {
                UserModel.id: user.user_id,
                UserModel.first_name: user.first_name,
                UserModel.last_name: user.last_name,
                UserModel.phone_number: str(user.phone_number),
                UserModel.hashed_password: user.password_hash,
                UserModel.role: user.role.value,
                UserModel.status: user.status.value,
                UserModel.created_at: user.created_at,
                UserModel.updated_at: user.updated_at,
            }
        )
        await session.execute(statement)

    async def get_by_phone(
        self, session: AsyncSession, phone_number: domain.PhoneNumber
    ) -> domain.User | None:
        statement = (
            sa.select(UserModel)
            .where(UserModel.phone_number == str(phone_number))
            .limit(1)
        )
        model = await session.scalar(statement)
        return self._to_domain(model) if model is not None else None

    async def get_by_id(
        self,
        session: AsyncSession,
        user_id: domain.UserId,
        db_lock: DBLock,
    ) -> domain.User | None:
        statement = sa.select(UserModel).where(UserModel.id == user_id).limit(1)
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)

        model = await session.scalar(statement)
        return self._to_domain(model) if model is not None else None

    async def update(self, session: AsyncSession, user: domain.User) -> None:
        statement = (
            sa.update(UserModel)
            .where(UserModel.id == user.user_id)
            .values(
                {
                    UserModel.first_name: user.first_name,
                    UserModel.last_name: user.last_name,
                    UserModel.phone_number: str(user.phone_number),
                    UserModel.hashed_password: user.password_hash,
                    UserModel.role: user.role.value,
                    UserModel.status: user.status.value,
                    UserModel.updated_at: user.updated_at,
                }
            )
        )
        await session.execute(statement)

    @staticmethod
    def _to_domain(model: UserModel) -> domain.User:
        return domain.User.rehydrate(
            user_id=domain.UserId(model.id),
            first_name=model.first_name,
            last_name=model.last_name,
            phone_number=domain.PhoneNumber(model.phone_number),
            password_hash=model.hashed_password,
            role=domain.PlatformRole(model.role),
            status=domain.AccountStatus(model.status),
            created_at=model.created_at,
            updated_at=model.updated_at,
        )
