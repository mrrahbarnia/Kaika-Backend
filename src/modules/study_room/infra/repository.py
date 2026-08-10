import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from .. import domain
from .db_models import Category, Room, RoomCategory, RoomMember


class CategoryRepo:
    async def count_existing_categories(
        self, session: AsyncSession, category_ids: list[domain.CategoryID]
    ) -> int:
        if not category_ids:
            return 0

        stmt = sa.select(sa.func.count(Category.id)).where(
            Category.id.in_(category_ids)
        )
        count = await session.scalar(stmt)
        return count or 0

    async def is_id_exist(
        self, session: AsyncSession, category_id: domain.CategoryID
    ) -> bool:
        stmt = sa.select(Category.id).where(Category.id == category_id).limit(1)
        category = await session.scalar(stmt)
        return bool(category)

    async def add(
        self, session: AsyncSession, category: domain.RoomCategory
    ) -> domain.CategoryID | None:
        stmt = (
            sa.insert(Category)
            .values(
                {
                    Category.id: category.id,
                    Category.name: category.name,
                    Category.parent_id: category.parent_id,
                }
            )
            .returning(Category.id)
        )
        category_id = await session.scalar(stmt)
        return category_id

    async def is_category_duplicate(
        self, session: AsyncSession, category: domain.RoomCategory
    ) -> bool:
        stmt = (
            sa.select(Category.name)
            .where(
                sa.and_(
                    Category.name == category.name,
                    Category.parent_id == category.parent_id,
                )
            )
            .limit(1)
        )
        category_name = await session.scalar(stmt)
        return bool(category_name)

    async def delete(
        self, session: AsyncSession, category_id: domain.CategoryID
    ) -> domain.CategoryID | None:
        stmt = (
            sa.delete(Category).where(Category.id == category_id).returning(Category.id)
        )
        deleted_id = await session.scalar(stmt)
        return deleted_id


class RoomRepo:
    async def is_invite_code_exist(
        self, session: AsyncSession, invite_code: str
    ) -> bool:
        stmt = (
            sa.select(Room.invite_code).where(Room.invite_code == invite_code).limit(1)
        )
        invite_code_result = await session.scalar(stmt)
        return bool(invite_code_result)

    async def add(
        self,
        session: AsyncSession,
        room: domain.Room,
    ) -> domain.RoomID | None:
        stmt = (
            sa.insert(Room)
            .values(
                {
                    Room.id: room.id,
                    Room.name: room.name,
                    Room.description: room.description,
                    Room.invite_code: room.invite_code.value,
                    Room.privacy: room.privacy,
                    Room.owner_id: room.owner_id,
                }
            )
            .returning(Room.id)
        )
        room_id = await session.scalar(stmt)
        return room_id

    async def add_categories(
        self,
        session: AsyncSession,
        room_id: domain.RoomID,
        category_ids: list[domain.CategoryID],
    ) -> None:
        stmt = sa.insert(RoomCategory).values(
            [
                {RoomCategory.room_id: room_id, RoomCategory.category_id: c}
                for c in category_ids
            ]
        )
        await session.execute(stmt)

    async def get_room_by_id(
        self, session: AsyncSession, room_id: domain.RoomID
    ) -> domain.Room | None:
        stmt = sa.select(Room).where(Room.id == room_id).limit(1)
        room = await session.scalar(stmt)
        if room is None:
            return None

        return domain.Room(
            id=room.id,
            name=room.name,
            description=room.description,
            invite_code=domain.RoomInviteCode(room.invite_code),
            privacy=room.privacy,
            owner_id=room.owner_id,
        )

    async def is_room_member_exist(
        self, session: AsyncSession, room_member: domain.RoomMember
    ) -> bool:
        stmt = (
            sa.select(RoomMember.room_id)
            .where(
                sa.and_(
                    RoomMember.room_id == room_member.room_id,
                    RoomMember.user_id == room_member.user_id,
                )
            )
            .limit(1)
        )
        member = await session.scalar(stmt)
        return bool(member)

    async def add_member(
        self, session: AsyncSession, member: domain.RoomMember
    ) -> domain.RoomMember | None:
        stmt = (
            sa.insert(RoomMember)
            .values(
                {
                    RoomMember.room_id: member.room_id,
                    RoomMember.user_id: member.user_id,
                    RoomMember.role: member.role,
                    RoomMember.status: member.status,
                }
            )
            .returning(RoomMember.room_id)
        )
        room_id = await session.scalar(stmt)
        if room_id is None:
            return None

        return member
