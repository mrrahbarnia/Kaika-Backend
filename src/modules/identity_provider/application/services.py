from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
    def __init__(self, jwt: JWT, password_encryptor: PasswordEncryptor):
        self._password_encryptor = password_encryptor
        self._jwt = jwt

    def encrypt_password(self, password: str) -> str:
        return self._password_encryptor.encrypt_password(password)

    def verify_password(self, password: str, hashed_password: str) -> bool:
        return self._password_encryptor.verify_password(password, hashed_password)

    def create_access_token(self, user_id: UserID) -> str:
        return self._jwt.create_access_token(
            token_payload={"user_id": user_id},
            access_token_expires_minute=15,
        )

    def create_refresh_token(self, user_id: UserID) -> str:
        return self._jwt.create_refresh_token(
            token_payload={"user_id": user_id},
            refresh_token_expires_day=7,
        )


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
                phone_number=req.phone_number,
                hashed_password=self._auth_service.encrypt_password(req.password),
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

            is_password_valid = self._auth_service.verify_password(
                password=req.password, hashed_password=user.hashed_password
            )
            if not is_password_valid:
                return Error.not_found(
                    entity="user",
                    field_name="phone_number",
                    field_value=req.phone_number,
                )

        access_token = self._auth_service.create_access_token(user.id)
        refresh_token = self._auth_service.create_refresh_token(user.id)
        return LoginResponse(access_token=access_token, refresh_token=refresh_token)
