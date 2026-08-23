from pydantic_settings import BaseSettings


class Validation(BaseSettings):
    ROOM_INVITE_CODE_LENGTH: int
    USER_INVITATION_CODE_LENGTH: int
