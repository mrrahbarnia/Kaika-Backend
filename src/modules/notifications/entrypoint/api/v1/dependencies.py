from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.identity.application import NotificationRecipientDirectory
from src.modules.identity.entrypoint.api.v1.dependencies import (
    get_notification_recipient_directory,
)
from src.shared.entrypoint.dependencies import get_session_maker

from .... import application
from ....infra import NotificationRepository


def get_repo() -> NotificationRepository:
    return NotificationRepository()


def get_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[NotificationRepository, Depends(get_repo)],
    recipient_directory: Annotated[
        NotificationRecipientDirectory,
        Depends(get_notification_recipient_directory),
    ],
) -> application.NotificationService:
    return application.NotificationService(
        repo=repo,
        recipient_directory=recipient_directory,
        session_maker=session_maker,
    )


def get_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[NotificationRepository, Depends(get_repo)],
    recipient_directory: Annotated[
        NotificationRecipientDirectory,
        Depends(get_notification_recipient_directory),
    ],
) -> application.NotificationQueryService:
    return application.NotificationQueryService(
        repo=repo,
        recipient_directory=recipient_directory,
        session_maker=session_maker,
    )
