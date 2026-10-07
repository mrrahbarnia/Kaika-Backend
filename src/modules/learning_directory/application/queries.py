from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .. import domain
from ..infra.repository import LearningDirectoryRepository
from .models import (
    AcademicStructureView,
    AcademicTrackView,
    CatalogItemView,
    CurriculumCatalogReadResult,
    CurriculumOptionView,
    DatasetReadResult,
    EducationStageView,
    GradeView,
    InstructorView,
    ResourceView,
)


class LearningDirectoryQueryService:
    def __init__(
        self,
        *,
        repo: LearningDirectoryRepository,
        session_maker: async_sessionmaker[AsyncSession],
        academic_manifest_revision: int,
    ) -> None:
        self._repo = repo
        self._session_maker = session_maker
        self._academic_manifest_revision = academic_manifest_revision

    async def read_catalog_items(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[CatalogItemView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).catalog
            if (match_any_version) or (version in known_versions):
                return DatasetReadResult(version=version, items=None)

            records = await self._repo.active_catalog_items(session)

        return DatasetReadResult(
            version=version,
            items=tuple(
                CatalogItemView(
                    item_id=item.item_id,
                    parent_id=item.parent_id,
                    name=item.name,
                    item_type=item.item_type,
                )
                for item in records
            ),
        )

    async def read_instructors(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[InstructorView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).instructors
            if match_any_version or version in known_versions:
                return DatasetReadResult(version=version, items=None)

            records = await self._repo.active_instructors(session)
        return DatasetReadResult(
            version=version,
            items=tuple(
                InstructorView(
                    instructor_id=item.instructor_id,
                    name=item.name,
                    catalog_ids=item.catalog_ids,
                )
                for item in records
            ),
        )

    async def read_resources(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[ResourceView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).resources
            if match_any_version or version in known_versions:
                return DatasetReadResult(version=version, items=None)

            records = await self._repo.active_resources(session)

        return DatasetReadResult(
            version=version,
            items=tuple(
                ResourceView(resource_id=item.resource_id, name=item.name)
                for item in records
            ),
        )

    async def read_academic_structure(
        self,
        *,
        known_versions: frozenset[int] = frozenset(),
        match_any_version: bool = False,
    ) -> DatasetReadResult[AcademicStructureView]:
        async with self._session_maker.begin() as session:
            version = (await self._repo.lock_versions_for_read(session)).academic
            if match_any_version or version in known_versions:
                return DatasetReadResult(version=version, items=None)

            stages = tuple(
                item
                for item in await self._repo.all_education_stages(session)
                if item.is_active
            )
            grades = tuple(
                item for item in await self._repo.all_grades(session) if item.is_active
            )
            tracks = tuple(
                item
                for item in await self._repo.all_academic_tracks(session)
                if item.is_active
            )
            curricula = tuple(
                item
                for item in await self._repo.all_curricula(session)
                if item.is_active
            )

        track_positions = {track.track_id: track.position for track in tracks}
        structure = AcademicStructureView(
            manifest_revision=self._academic_manifest_revision,
            stages=tuple(
                EducationStageView(
                    stage_id=stage.stage_id,
                    code=stage.code,
                    name=stage.name,
                    grades=tuple(
                        GradeView(
                            grade_id=grade.grade_id,
                            code=grade.code,
                            name=grade.name,
                            ordinal=grade.ordinal,
                            curricula=tuple(
                                CurriculumOptionView(
                                    curriculum_id=curriculum.curriculum_id,
                                    track_id=curriculum.track_id,
                                )
                                for curriculum in sorted(
                                    (
                                        item
                                        for item in curricula
                                        if item.grade_id == grade.grade_id
                                    ),
                                    key=lambda item: (
                                        -1
                                        if item.track_id is None
                                        else track_positions[item.track_id]
                                    ),
                                )
                            ),
                        )
                        for grade in sorted(
                            (
                                item
                                for item in grades
                                if item.stage_id == stage.stage_id
                            ),
                            key=lambda item: item.position,
                        )
                    ),
                )
                for stage in sorted(stages, key=lambda item: item.position)
            ),
            tracks=tuple(
                AcademicTrackView(
                    track_id=track.track_id,
                    code=track.code,
                    name=track.name,
                )
                for track in sorted(tracks, key=lambda item: item.position)
            ),
        )
        return DatasetReadResult(version=version, items=(structure,))

    async def read_curriculum_catalog_items(
        self,
        curriculum_id: domain.CurriculumId,
        *,
        known_versions: frozenset[tuple[int, int]] = frozenset(),
        match_any_version: bool = False,
    ) -> CurriculumCatalogReadResult | None:
        from ..infra.repository import PostgresCurriculumLookup

        async with self._session_maker.begin() as session:
            versions = await self._repo.lock_versions_for_read(session)
            current = (versions.catalog, versions.academic)
            lookup = PostgresCurriculumLookup()
            if not await lookup.exists(session, curriculum_id):
                return None
            if match_any_version or current in known_versions:
                return CurriculumCatalogReadResult(
                    catalog_version=versions.catalog,
                    academic_version=versions.academic,
                    items=None,
                )
            records = await lookup.relevant_active_catalog_items(
                session, curriculum_id
            )
            assert records is not None
        return CurriculumCatalogReadResult(
            catalog_version=versions.catalog,
            academic_version=versions.academic,
            items=tuple(
                CatalogItemView(
                    item_id=item.item_id,
                    parent_id=item.parent_id,
                    name=item.name,
                    item_type=item.item_type,
                )
                for item in records
            ),
        )
