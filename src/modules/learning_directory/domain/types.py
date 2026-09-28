from enum import StrEnum, auto
from typing import NewType
from uuid import UUID

CatalogItemId = NewType("CatalogItemId", UUID)
InstructorId = NewType("InstructorId", UUID)
ResourceId = NewType("ResourceId", UUID)


class CatalogItemType(StrEnum):
    SUBJECT = auto()
    COURSE = auto()
    CHAPTER = auto()
    SECTION = auto()
    DISCOURSE = auto()
    SUBTOPIC = auto()

