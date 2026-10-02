from enum import StrEnum, auto
from typing import NewType
from uuid import UUID

CatalogItemId = NewType("CatalogItemId", UUID)
InstructorId = NewType("InstructorId", UUID)
ResourceId = NewType("ResourceId", UUID)
EducationStageId = NewType("EducationStageId", UUID)
GradeId = NewType("GradeId", UUID)
AcademicTrackId = NewType("AcademicTrackId", UUID)
CurriculumId = NewType("CurriculumId", UUID)


class CatalogItemType(StrEnum):
    SUBJECT = auto()
    COURSE = auto()
    CHAPTER = auto()
    SECTION = auto()
    DISCOURSE = auto()
    SUBTOPIC = auto()


class EducationStageCode(StrEnum):
    ELEMENTARY = auto()
    LOWER_SECONDARY = auto()
    UPPER_SECONDARY = auto()


class AcademicTrackCode(StrEnum):
    MATHEMATICS = auto()
    EXPERIMENTAL_SCIENCES = auto()
    HUMANITIES = auto()
