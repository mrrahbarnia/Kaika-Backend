from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.config import ENVS
from src.shared.service import Error

from ..domain import UserID
from ..infra import JWT, PasswordEncryptor, UserRepo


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
    def __init__(
        self,
        repo: UserRepo,
        session_maker: async_sessionmaker[AsyncSession],
        jwt: JWT,
        password_encryptor: PasswordEncryptor,
    ):
        self._repo = repo
        self._session_maker = session_maker
        self._password_encryptor = password_encryptor
        self._jwt = jwt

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
                phone_number=req.phone_number,
                hashed_password=self._password_encryptor.encrypt_password(req.password),
            )
            if not created_user_id:
                return Error.internal_error(details="Database internal error")

        return RegisterResponse(user_id=created_user_id)

    async def login(self, req: LoginRequest) -> LoginResponse | Error:
        async with self._session_maker.begin() as session:
            user = await self._repo.get_by_phone_number(
                session=session, phone_number=req.phone_number
            )
            if not user:
                return Error.not_found(
                    entity="user",
                    field_name="phone_number",
                    field_value=req.phone_number,
                )
            if user.is_active is False:
                return Error.validation_error(message="Activate the account first")

            is_password_valid = self._password_encryptor.verify_password(
                plain_password=req.password, hashed_password=user.hashed_password
            )
            if not is_password_valid:
                return Error.not_found(
                    entity="user",
                    field_name="phone_number",
                    field_value=req.phone_number,
                )

        access_token = self._jwt.create_access_token(
            {"user_id": user.id, "role": user.role_name},
            ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        )
        refresh_token = self._jwt.create_refresh_token(
            {"user_id": user.id, "role": user.role_name},
            ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
        )
        return LoginResponse(access_token=access_token, refresh_token=refresh_token)


class UserService:
    def __init__(
        self,
    ) -> None: ...
