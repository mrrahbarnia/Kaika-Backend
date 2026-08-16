from dataclasses import dataclass
from datetime import datetime

from . import types


@dataclass(frozen=True)
class ActiveMembershipSnapshot:
    room_id: types.RoomId
    user_id: types.UserId
    joined_at: datetime


@dataclass(frozen=True)
class SessionSnapshot:
    room_id: types.RoomId
    user_id: types.UserId
    started_at: datetime


@dataclass(frozen=True)
class ContributionTarget:
    room_id: types.RoomId


class ContributionTargetResolver:
    @staticmethod
    def resolve(
        *,
        user_id: types.UserId,
        memberships: list[ActiveMembershipSnapshot],
        sessions: list[SessionSnapshot],
        occurred_at: datetime | None = None,
    ) -> ContributionTarget | None:
        active = {
            membership.room_id: membership
            for membership in memberships
            if membership.user_id == user_id
            and (occurred_at is None or membership.joined_at <= occurred_at)
        }

        eligible_sessions = [
            session
            for session in sessions
            if session.user_id == user_id and session.room_id in active
            and (occurred_at is None or session.started_at <= occurred_at)
        ]

        if eligible_sessions:
            latest_eligible_session = max(
                eligible_sessions, key=lambda item: (item.started_at, str(item.room_id))
            )
            return ContributionTarget(latest_eligible_session.room_id)

        if active:
            latest_active_session = max(
                active.values(), key=lambda item: (item.joined_at, str(item.room_id))
            )
            return ContributionTarget(latest_active_session.room_id)

        return None
