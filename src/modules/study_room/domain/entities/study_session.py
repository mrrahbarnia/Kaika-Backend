from dataclasses import dataclass
from datetime import datetime

from src.modules.identity_provider.domain import UserID

from ..value_objects import RoomID


@dataclass
class StudySession:
    room_id: RoomID
    started_by_user_id: UserID
    started_at: datetime
    ended_at: datetime | None = None
