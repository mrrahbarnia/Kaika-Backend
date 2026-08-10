from dataclasses import dataclass
from secrets import choice
from string import ascii_uppercase, digits

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from src.core.config import ENVS
from src.modules.identity_provider.domain import RoleEnum, UserID
from src.shared.service import Error

from .. import domain
from ..infra import CategoryRepo, RoomRepo


@dataclass(frozen=True)
class CreateCategoryRequest:
    name: str
    description: str
    parent_id: domain.CategoryID | None = None


@dataclass(frozen=True)
class CreateCategoryOut:
    id: domain.CategoryID


@dataclass(frozen=True)
class DeleteCategoryIn:
    category_id: domain.CategoryID


class CategoryService:
    def __init__(
        self, repo: CategoryRepo, session_maker: async_sessionmaker[AsyncSession]
    ):
        self._repo = repo
        self._session_maker = session_maker

    async def create(
        self, requested_user_role: RoleEnum, req: CreateCategoryRequest
    ) -> CreateCategoryOut | Error:
        if requested_user_role != RoleEnum.ADMIN:
            return Error.forbidden(message="Only admin can create a category")

        category = domain.RoomCategory.create(
            id=domain.CategoryID(uuid7()), name=req.name, parent_id=req.parent_id
        )

        async with self._session_maker.begin() as session:
            if (req.parent_id is not None) and (
                not await self._repo.is_id_exist(
                    session=session, category_id=req.parent_id
                )
            ):
                return Error.not_found(
                    entity="category",
                    field_name="parent_id",
                    field_value=req.parent_id,
                )

            if await self._repo.is_category_duplicate(session, category):
                return Error.already_exist(
                    entity="category",
                    duplicated_field="(name, parent_id)",
                    duplicated_value=f"{(req.name, req.parent_id)}",
                )

            category_id = await self._repo.add(session, category)
            if not category_id:
                return Error.internal_error(details="Database internal error.")

        return CreateCategoryOut(id=category_id)

    async def delete(
        self, requested_user_role: RoleEnum, req: DeleteCategoryIn
    ) -> None | Error:
        if requested_user_role != RoleEnum.ADMIN:
            return Error.forbidden(message="Only admin can delete a category")
        async with self._session_maker.begin() as session:
            if not await self._repo.delete(
                session=session, category_id=req.category_id
            ):
                return Error.internal_error(details="Database internal error.")
        return None


@dataclass(frozen=True)
class CreateRoomRequest:
    name: str
    description: str | None
    privacy: domain.RoomPrivacy
    category_ids: list[domain.CategoryID]


@dataclass(frozen=True)
class CreateRoomResponse:
    room_id: domain.RoomID
    invite_code: domain.RoomInviteCode


@dataclass(frozen=True)
class EnterRoomRequest:
    room_id: domain.RoomID


@dataclass(frozen=True)
class EnterRoomResponse:
    room_id: domain.RoomID
    user_id: UserID
    role: domain.RoomMemberRole
    status: domain.RoomMemberStatus


class StudyRoomService:
    def __init__(
        self,
        room_repo: RoomRepo,
        category_repo: CategoryRepo,
        session_maker: async_sessionmaker[AsyncSession],
    ):
        self._room_repo = room_repo
        self._session_maker = session_maker
        self._category_repo = category_repo

    async def create_room(
        self, requested_user_id: UserID, req: CreateRoomRequest
    ) -> CreateRoomResponse | Error:
        category_ids = list(dict.fromkeys(req.category_ids))

        async with self._session_maker.begin() as session:
            existing_categories_count = (
                await self._category_repo.count_existing_categories(
                    session=session, category_ids=category_ids
                )
            )
            if existing_categories_count != len(category_ids):
                return Error.not_found(
                    entity="category",
                    field_name="category_ids",
                    field_value=req.category_ids,
                )

            invite_code = await self._create_unique_invite_code(session=session)
            room = domain.Room.create(
                id=domain.RoomID(uuid7()),
                name=req.name,
                description=req.description,
                invite_code=invite_code,
                privacy=req.privacy,
                owner_id=requested_user_id,
            )

            room_id = await self._room_repo.add(session=session, room=room)
            if room_id is None:
                return Error.internal_error(details="Database internal error")

            owner_member = domain.RoomMember.create(
                room_id=room_id,
                user_id=requested_user_id,
                status=domain.RoomMemberStatus.ACTIVE,
                role=domain.RoomMemberRole.OWNER,
            )

            if not await self._room_repo.add_member(
                session=session, member=owner_member
            ):
                return Error.internal_error(details="Database internal error")

            await self._room_repo.add_categories(
                session=session, room_id=room_id, category_ids=req.category_ids
            )

        return CreateRoomResponse(room_id=room_id, invite_code=invite_code)

    async def enter_room(
        self, requested_user_id: UserID, req: EnterRoomRequest
    ) -> EnterRoomResponse | Error:
        async with self._session_maker.begin() as session:
            room = await self._room_repo.get_room_by_id(
                session=session, room_id=req.room_id
            )
            if room is None:
                return Error.not_found(
                    entity="room", field_name="room_id", field_value=req.room_id
                )

            room_member = domain.RoomMember.entering_member(
                room=room, user_id=requested_user_id
            )

            is_room_member_exist = await self._room_repo.is_room_member_exist(
                session=session, room_member=room_member
            )
            if is_room_member_exist:
                return Error.already_exist(
                    entity="room_member",
                    duplicated_field="(room_id, user_id)",
                    duplicated_value=f"({req.room_id, requested_user_id})",
                )

            created_member = await self._room_repo.add_member(
                session=session, member=room_member
            )
            if created_member is None:
                return Error.internal_error(details="Database internal error")

        return EnterRoomResponse(
            room_id=created_member.room_id,
            user_id=created_member.user_id,
            role=created_member.role,
            status=created_member.status,
        )

    async def _create_unique_invite_code(
        self, session: AsyncSession
    ) -> domain.RoomInviteCode:
        alphabet = ascii_uppercase + digits
        for _ in range(10):
            value = "".join(
                choice(alphabet) for _ in range(ENVS.VALIDATION.ROOM_INVITE_CODE_LENGTH)
            )
            if not await self._room_repo.is_invite_code_exist(
                session=session, invite_code=value
            ):
                return domain.RoomInviteCode(value=value)

        raise RuntimeError("Could not create a unique room invite code")
