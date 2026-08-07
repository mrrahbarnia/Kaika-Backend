from typing import Annotated

from fastapi import Depends

from ....application import AuthService
from ....infra import PasswordEncryptor, UserRepo


def get_password_encryptor() -> PasswordEncryptor:
    return PasswordEncryptor()


def get_auth_service(
    password_encryptor: Annotated[PasswordEncryptor, Depends(get_password_encryptor)],
) -> AuthService:
    return AuthService(password_encryptor)


def get_repo() -> UserRepo:
    return UserRepo()
