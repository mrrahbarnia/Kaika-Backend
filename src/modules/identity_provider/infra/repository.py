import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from ..domain import UserID
from .db_models import User


class UserRepo:
    async def is_phone_number_exist(
        self, session: AsyncSession, phone_number: str
    ) -> bool:
        stmt = (
            sa.select(User.phone_number)
            .where(User.phone_number == phone_number)
            .limit(1)
        )

        exist = await session.scalar(stmt)
        return bool(exist)

    async def add(
        self,
        session: AsyncSession,
        first_name: str,
        last_name: str,
        phone_number: str,
        hashed_password: str,
    ) -> UserID | None:
        stmt = (
            sa.insert(User)
            .values(
                {
                    User.first_name: first_name,
                    User.last_name: last_name,
                    User.phone_number: phone_number,
                    User.hashed_password: hashed_password,
                }
            )
            .returning(User.id)
        )

        user_id = await session.scalar(stmt)
        return user_id

    async def get_by_phone_number(
        self, session: AsyncSession, phone_number: str
    ) -> User | None:
        stmt = sa.select(User).where(User.phone_number == phone_number).limit(1)

        user = await session.scalar(stmt)
        return user
