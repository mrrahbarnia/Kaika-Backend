from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto

from src.shared.const import AggregateRoot

from . import errors, events, types


@dataclass(frozen=True)
class RoomContribution:
    contribution_id: types.ContributionId
    room_id: types.RoomId
    user_id: types.UserId
    xp_transaction_id: types.XPTransactionId
    amount: int
    occurred_at: datetime

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise errors.InvalidContributionAmount()
        if (
            self.occurred_at.utcoffset() is None
            or self.occurred_at.utcoffset().total_seconds() != 0
        ):
            raise ValueError("contribution timestamps must be timezone-aware UTC")


class LevelCriterionMetric(StrEnum):
    CONTRIBUTION_XP = auto()


@dataclass(frozen=True)
class RoomLevelCriterion:
    metric: LevelCriterionMetric
    threshold: int

    def __post_init__(self) -> None:
        if self.threshold < 0:
            raise ValueError("level criterion threshold cannot be negative")


@dataclass(frozen=True)
class RoomLevelRequirement:
    level: int
    cumulative_xp_required: int

    def __post_init__(self) -> None:
        if (self.level < 1) or (self.cumulative_xp_required < 0):
            raise ValueError("invalid level requirement")

    @property
    def criteria(self) -> tuple[RoomLevelCriterion, ...]:
        return (
            RoomLevelCriterion(
                metric=LevelCriterionMetric.CONTRIBUTION_XP,
                threshold=self.cumulative_xp_required,
            ),
        )


class RoomProgression(AggregateRoot):
    def __init__(
        self,
        *,
        room_id: types.RoomId,
        current_level: int = 1,
        total_contribution_xp: int = 0,
        contributions: tuple[RoomContribution, ...] = (),
    ) -> None:
        super().__init__()
        if (current_level < 1) or (total_contribution_xp < 0):
            raise ValueError("invalid progression state")

        self.room_id = room_id
        self.current_level = current_level
        self.total_contribution_xp = total_contribution_xp
        self._contributions = list(contributions)
        self._processed_transactions = {
            item.xp_transaction_id for item in contributions
        }

    @property
    def contributions(self) -> tuple[RoomContribution, ...]:
        return tuple(self._contributions)

    def add_contribution(
        self,
        *,
        contribution_id: types.ContributionId,
        user_id: types.UserId,
        xp_transaction_id: types.XPTransactionId,
        amount: int,
        occurred_at: datetime,
        requirements: list[RoomLevelRequirement],
    ) -> bool:
        if occurred_at.utcoffset() is None or occurred_at.utcoffset().total_seconds() != 0:
            raise ValueError("contribution timestamps must be timezone-aware UTC")
        if amount <= 0:
            raise errors.InvalidContributionAmount(
                "only positive XP grants are supported"
            )

        if xp_transaction_id in self._processed_transactions:
            return False

        indexed = self._validate_requirements(requirements)

        contribution = RoomContribution(
            contribution_id,
            self.room_id,
            user_id,
            xp_transaction_id,
            amount,
            occurred_at,
        )

        self._contributions.append(contribution)
        self._processed_transactions.add(xp_transaction_id)
        self.total_contribution_xp += amount

        self._record(
            events.RoomContributionAdded(
                contribution_id=contribution_id,
                room_id=self.room_id,
                user_id=user_id,
                xp_transaction_id=xp_transaction_id,
                amount=amount,
                occurred_at=occurred_at,
            )
        )

        while True:
            next_level = self.current_level + 1
            requirement = indexed.get(next_level)
            if requirement is None:
                break
            if self.total_contribution_xp < requirement.cumulative_xp_required:
                break
            previous = self.current_level
            self.current_level = next_level
            self._record(
                events.RoomLeveledUp(
                    room_id=self.room_id,
                    previous_level=previous,
                    new_level=next_level,
                    occurred_at=occurred_at,
                )
            )
        return True

    def _validate_requirements(
        self, requirements: list[RoomLevelRequirement]
    ) -> dict[int, RoomLevelRequirement]:
        indexed = {item.level: item for item in requirements}

        if len(indexed) != len(requirements):
            raise errors.MissingLevelRequirement("duplicate level requirement")

        previous_xp = -1
        for level in range(1, max(indexed, default=self.current_level) + 1):
            requirement = indexed.get(level)

            if requirement is None:
                raise errors.MissingLevelRequirement(
                    f"missing requirement for level {level}"
                )

            if requirement.cumulative_xp_required <= previous_xp:
                raise errors.MissingLevelRequirement("requirements must increase")

            previous_xp = requirement.cumulative_xp_required

        return indexed
