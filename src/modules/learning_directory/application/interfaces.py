from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

type AcademicTrack = Literal["mathematics", "experimental_sciences", "humanities"]


@dataclass(frozen=True, kw_only=True)
class AcademicContextRecord:
    grade_ordinal: int
    track_code: AcademicTrack | None


@dataclass(frozen=True, kw_only=True)
class CatalogItemDetails:
    catalog_id: UUID
    name: str
    subject_name: str | None
    item_type: str


class CatalogItemLookup(Protocol):
    async def is_active(
        self,
        session: AsyncSession,
        item_id: UUID,
        *,
        expected_type: str | None = None,
    ) -> bool: ...

    async def active_ids(
        self,
        session: AsyncSession,
        item_ids: frozenset[UUID],
        *,
        allowed_types: frozenset[str] | None = None,
    ) -> frozenset[UUID]: ...

    async def get_catalog_details_batch(
        self,
        session: AsyncSession,
        catalog_ids: frozenset[UUID],
    ) -> dict[UUID, CatalogItemDetails]: ...


class DirectoryReferenceLookup(Protocol):
    async def active_resource_ids(
        self, session: AsyncSession, resource_ids: frozenset[UUID]
    ) -> frozenset[UUID]: ...

    async def active_instructor_ids(
        self, session: AsyncSession, instructor_ids: frozenset[UUID]
    ) -> frozenset[UUID]: ...


class CurriculumLookup(Protocol):
    async def is_selectable(
        self, session: AsyncSession, curriculum_id: UUID
    ) -> bool: ...

    async def exists(self, session: AsyncSession, curriculum_id: UUID) -> bool: ...

    async def curriculum_ids_for_active_grades(
        self, session: AsyncSession, grade_ids: frozenset[UUID]
    ) -> frozenset[UUID] | None: ...

    async def relevant_active_ids(
        self,
        session: AsyncSession,
        curriculum_id: UUID,
        item_ids: frozenset[UUID],
        *,
        allowed_types: frozenset[str] | None = None,
    ) -> frozenset[UUID]: ...

    async def get_academic_context(
        self, session: AsyncSession, curriculum_id: UUID
    ) -> AcademicContextRecord | None: ...
