from enum import StrEnum, auto
from typing import NewType
from uuid import UUID

PlanId = NewType("PlanId", UUID)
FavoritePlanId = NewType("FavoritePlanId", UUID)
FavoritePlanBlockId = NewType("FavoritePlanBlockId", UUID)
FavoritePlanTodoId = NewType("FavoritePlanTodoId", UUID)
PlanBlockId = NewType("PlanBlockId", UUID)
PlanTodoId = NewType("PlanTodoId", UUID)
StudentId = NewType("StudentId", UUID)
CreatorId = NewType("CreatorId", UUID)
CatalogId = NewType("CatalogId", UUID)
ResourceId = NewType("ResourceId", UUID)
InstructorId = NewType("InstructorId", UUID)
SessionId = NewType("SessionId", UUID)


class BlockKind(StrEnum):
    ACTIVITY = auto()
    STUDY = auto()
    REVIEW = auto()
    VIDEO = auto()
    QUESTIONS = auto()


class QuestionType(StrEnum):
    TEST = auto()
    DESCRIPTIVE = auto()


class QuestionMode(StrEnum):
    EDUCATIONAL = auto()
    PRACTICE = auto()
    TIMED = auto()
    EXAM = auto()
    REVIEW = auto()


class QuestionOutcomeReason(StrEnum):
    CARELESSNESS = auto()
    CONCEPTUAL_WEAKNESS = auto()
    FORGETFULNESS = auto()
    CALCULATION_PROBLEM = auto()
    TIME_SHORTAGE = auto()
    OPTION_HESITATION = auto()
    OTHER = auto()
