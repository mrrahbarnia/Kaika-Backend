from dataclasses import dataclass

from ..value_objects import CategoryID


@dataclass
class RoomCategory:
    id: CategoryID
    name: str
    parent_id: CategoryID | None = None

    @classmethod
    def create(
        cls, id: CategoryID, name: str, parent_id: CategoryID | None = None
    ) -> "RoomCategory":
        return RoomCategory(id=id, name=name, parent_id=parent_id)
