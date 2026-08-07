from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.service import Error

from ..domain import UserID
from ..infra import PasswordEncryptor, UserRepo


@dataclass(frozen=True)
class RegisterRequest:
    first_name: str
    last_name: str
    phone_number: str
    password: str


@dataclass(frozen=True)
class RegisterResponse:
    user_id: UserID


@dataclass(frozen=True)
class LoginRequest:
    phone_number: str
    password: str


@dataclass(frozen=True)
class LoginResponse:
    access_token: str
    refresh_token: str


class AuthService:
    def __init__(self, password_encryptor: PasswordEncryptor):
        self._password_encryptor = password_encryptor

    def encrypt_password(self, password: str) -> str:
        return self._password_encryptor.encrypt_password(password)


class UserService:
    def __init__(
        self,
        auth_service: AuthService,
        repo: UserRepo,
        session_maker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._auth_service = auth_service
        self._repo = repo
        self._session_maker = session_maker

    async def register(self, req: RegisterRequest) -> RegisterResponse | Error:
        async with self._session_maker.begin() as session:
            is_phone_number_exist = await self._repo.is_phone_number_exist(
                session=session, phone_number=req.phone_number
            )
            if is_phone_number_exist:
                return Error.already_exist(
                    entity="user",
                    duplicated_field="phone_number",
                    duplicated_value=req.phone_number,
                )

            created_user_id = await self._repo.add(
                session=session,
                first_name=req.first_name,
                last_name=req.last_name,
                phone_number=req.last_name,
                hashed_password=self._auth_service.encrypt_password(req.password),
            )
            if not created_user_id:
                return Error.internal_error(details="Database internal error")

        return RegisterResponse(user_id=created_user_id)

    # async def login(self): ...
