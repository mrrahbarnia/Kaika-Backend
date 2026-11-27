from collections.abc import Mapping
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
    subject_id: UUID
    subject_name: str | None
    item_type: str
    course_id: UUID | None = None
    course_name: str | None = None


class CatalogItemLookup(Protocol):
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
    async def is_selectable(self, curriculum_id: UUID) -> bool: ...

    async def curriculum_ids_for_active_grades(
        self, grade_ids: frozenset[UUID]
    ) -> frozenset[UUID] | None: ...

    async def get_selectable_curriculum_ids(
        self, student_curriculum_id: UUID
    ) -> frozenset[UUID]: ...

    async def validate_section_leaves(
        self,
        session: AsyncSession,
        student_curriculum_id: UUID,
        section_ids: frozenset[UUID],
    ) -> bool: ...

    async def valid_section_leaf_ids(
        self,
        session: AsyncSession,
        student_curriculum_id: UUID,
        section_ids: frozenset[UUID],
    ) -> frozenset[UUID]: ...

    async def validate_subject_sections(
        self,
        session: AsyncSession,
        curriculum_id: UUID,
        *,
        subject_sections: Mapping[UUID, frozenset[UUID]],
    ) -> bool: ...

    async def get_academic_context(
        self, curriculum_id: UUID
    ) -> AcademicContextRecord | None: ...
