from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.shared.entrypoint.dependencies import get_session_maker

from ....application import (
    CatalogItemLookup,
    CurriculumLookup,
    DirectoryReferenceLookup,
    LearningDirectoryQueryService,
)
from ....infra import (
    LearningDirectoryRepository,
    PostgresCatalogItemLookup,
    PostgresCurriculumLookup,
    PostgresDirectoryReferenceLookup,
    get_bundled_directory_manifests,
)


def get_learning_directory_repo() -> LearningDirectoryRepository:
    return LearningDirectoryRepository()


def get_catalog_item_lookup() -> CatalogItemLookup:
    return PostgresCatalogItemLookup()


def get_curriculum_lookup() -> CurriculumLookup:
    return PostgresCurriculumLookup()


def get_directory_reference_lookup() -> DirectoryReferenceLookup:
    return PostgresDirectoryReferenceLookup()


def get_learning_directory_query_service(
    session_maker: Annotated[
        async_sessionmaker[AsyncSession], Depends(get_session_maker)
    ],
    repo: Annotated[LearningDirectoryRepository, Depends(get_learning_directory_repo)],
) -> LearningDirectoryQueryService:
    manifests = get_bundled_directory_manifests()
    return LearningDirectoryQueryService(
        repo=repo,
        session_maker=session_maker,
        academic_manifest_revision=manifests.academic.revision,
    )
