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
