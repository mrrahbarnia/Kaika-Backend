from passlib.context import CryptContext


class PasswordEncryptor:
    def __init__(self) -> None:
        self._pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

    def hash(self, password: str) -> str:
        return self._pwd_context.hash(password)

    def verify(self, password: str, password_hash: str) -> bool:
        return self._pwd_context.verify(password, password_hash)
