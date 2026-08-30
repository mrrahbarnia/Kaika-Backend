from typing import NewType
from uuid import UUID

PlanId = NewType("PlanId", UUID)
PlanBlockId = NewType("PlanBlockId", UUID)
PlanTodoId = NewType("PlanTodoId", UUID)
StudentId = NewType("StudentId", UUID)
CreatorId = NewType("CreatorId", UUID)
CatalogId = NewType("CatalogId", UUID)
ResourceId = NewType("ResourceId", UUID)
InstructorId = NewType("InstructorId", UUID)
