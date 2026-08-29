from typing import NewType
from uuid import UUID

CatalogItemId = NewType("CatalogItemId", UUID)
InstructorId = NewType("InstructorId", UUID)
ResourceId = NewType("ResourceId", UUID)
