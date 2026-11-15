import asyncio
from dataclasses import replace

import pytest
import sqlalchemy as sa
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.learning_directory import domain
from src.modules.learning_directory.application import LearningDirectoryBootstrapService
from src.modules.learning_directory.infra import (
    CurriculumLookupService,
    LearningDirectoryRepository,
    PostgresCatalogItemLookup,
    get_bundled_directory_manifests,
)
from src.shared.entrypoint.dependencies import get_redis_client, get_session_maker

from .support import ContainerEndpoints

DIRECTORY_MANIFESTS = get_bundled_directory_manifests()


def _configure(endpoints: ContainerEndpoints) -> async_sessionmaker[AsyncSession]:
    ENVS.POSTGRESQL.HOST = endpoints.postgres_host
    ENVS.POSTGRESQL.PORT = str(endpoints.postgres_port)
    ENVS.POSTGRESQL.USERNAME = endpoints.postgres_user
    ENVS.POSTGRESQL.PASSWORD = endpoints.postgres_password
    ENVS.POSTGRESQL.DATABASE = endpoints.postgres_database
    ENVS.REDIS.HOST = endpoints.redis_host
    ENVS.REDIS.PORT = endpoints.redis_port

    async def _init_extensions() -> None:
        temp_engine = create_async_engine(ENVS.POSTGRESQL.get_url)
        async with temp_engine.begin() as conn:
            await conn.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm;"))
        await temp_engine.dispose()

    asyncio.run(_init_extensions())

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    # command.check(config)
    engine = create_async_engine(ENVS.POSTGRESQL.get_url)
    return async_sessionmaker(engine, expire_on_commit=False)


def _service(
    session_maker: async_sessionmaker[AsyncSession],
) -> LearningDirectoryBootstrapService:
    return LearningDirectoryBootstrapService(
        repo=LearningDirectoryRepository(),
        session_maker=session_maker,
    )


@pytest.mark.e2e
def test_directory_reconciliation_and_etags(
    learning_directory_containers: ContainerEndpoints,
) -> None:
    session_maker = _configure(learning_directory_containers)

    async def scenario() -> None:
        redis_client = Redis.from_url(  # # type: ignore
            ENVS.REDIS.get_url, decode_responses=False
        )
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        app.dependency_overrides[get_redis_client] = lambda: redis_client
        bootstrap = _service(session_maker)
        await bootstrap.seed_required_data()

        try:
            initial = await bootstrap.reconcile(
                catalog_manifest=DIRECTORY_MANIFESTS.catalog,
                instructor_manifest=DIRECTORY_MANIFESTS.instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert initial.catalog.version == 1
            assert initial.instructors.version == 1
            assert initial.resources.version == 1
            assert initial.academic.version == 1
            assert initial.catalog.inserted_count == len(DIRECTORY_MANIFESTS.catalog)
            assert initial.instructors.inserted_count == len(
                DIRECTORY_MANIFESTS.instructors
            )
            assert initial.resources.inserted_count == len(DIRECTORY_MANIFESTS.resources)
            curricula_with_catalog_items = [
                c for c in DIRECTORY_MANIFESTS.academic.curricula if c.catalog_ids
            ]
            assert initial.academic.inserted_count == 0
            assert initial.academic.updated_count == len(curricula_with_catalog_items)

            unchanged = await bootstrap.reconcile(
                catalog_manifest=DIRECTORY_MANIFESTS.catalog,
                instructor_manifest=DIRECTORY_MANIFESTS.instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert not unchanged.changed
            assert unchanged.catalog.version == 1
            assert unchanged.instructors.version == 1
            assert unchanged.resources.version == 1
            assert unchanged.academic.version == 1
            assert unchanged.academic.updated_count == 0

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                catalog = await client.get("/v1/learning-directory/catalog-items")
                assert catalog.status_code == 200
                assert catalog.headers["etag"] == '"catalog-items-v1"'
                assert catalog.headers["cache-control"] == "no-cache"
                assert len(catalog.json()) == len(DIRECTORY_MANIFESTS.catalog)
                assert set(catalog.json()[0]) == {
                    "id",
                    "parent_id",
                    "name",
                    "item_type",
                }
                assert catalog.json()[0]["item_type"] == domain.CatalogItemType.SUBJECT

                instructors = await client.get("/v1/learning-directory/instructors")
                assert instructors.status_code == 200
                assert instructors.headers["etag"] == '"instructors-v1"'
                assert instructors.json() == [
                    {
                        "id": str(DIRECTORY_MANIFESTS.instructors[0].instructor_id),
                        "name": DIRECTORY_MANIFESTS.instructors[0].name,
                        "catalog_ids": sorted(
                            str(cid)
                            for cid in DIRECTORY_MANIFESTS.instructors[0].catalog_ids
                        ),
                    }
                ]

                resources = await client.get("/v1/learning-directory/resources")
                assert resources.status_code == 200
                assert resources.headers["etag"] == '"resources-v1"'
                assert resources.json() == sorted(
                    [
                        {
                            "id": str(r.resource_id),
                            "name": r.name,
                        }
                        for r in DIRECTORY_MANIFESTS.resources
                    ],
                    key=lambda x: x["id"],
                )

                academic = await client.get(
                    "/v1/learning-directory/academic-structure"
                )
                assert academic.status_code == 200
                assert academic.headers["etag"] == '"academic-structure-v1"'
                assert academic.json()["manifest_revision"] == 3
                assert len(academic.json()["stages"]) == 1
                assert sum(
                    len(stage["grades"]) for stage in academic.json()["stages"]
                ) == 3
                assert len(academic.json()["tracks"]) == 3

                grade_eleven = next(
                    grade
                    for grade in DIRECTORY_MANIFESTS.academic.grades
                    if grade.ordinal == 11
                )
                mathematics_track_id = next(
                    track.track_id
                    for track in DIRECTORY_MANIFESTS.academic.tracks
                    if track.code is domain.AcademicTrackCode.MATHEMATICS
                )
                humanities_track_id = next(
                    track.track_id
                    for track in DIRECTORY_MANIFESTS.academic.tracks
                    if track.code is domain.AcademicTrackCode.HUMANITIES
                )
                curriculum = next(
                    item
                    for item in DIRECTORY_MANIFESTS.academic.curricula
                    if item.grade_id == grade_eleven.grade_id
                    and item.track_id == mathematics_track_id
                )
                curriculum_catalog = await client.get(
                    f"/v1/learning-directory/curricula/"
                    f"{curriculum.curriculum_id}/catalog-items"
                )
                assert curriculum_catalog.status_code == 200
                assert curriculum_catalog.headers["etag"] == (
                    '"catalog-items-v1-academic-v1"'
                )
                assert len(curriculum_catalog.json()) == 17
                assert {item["id"] for item in curriculum_catalog.json()}.issubset(
                    {str(item.item_id) for item in DIRECTORY_MANIFESTS.catalog}
                )
                humanities_curriculum = next(
                    item
                    for item in DIRECTORY_MANIFESTS.academic.curricula
                    if item.grade_id == grade_eleven.grade_id
                    and item.track_id == humanities_track_id
                )
                unrelated_catalog = await client.get(
                    f"/v1/learning-directory/curricula/"
                    f"{humanities_curriculum.curriculum_id}/catalog-items"
                )
                assert unrelated_catalog.status_code == 200
                assert unrelated_catalog.json() == []

                curriculum_not_modified = await client.get(
                    f"/v1/learning-directory/curricula/"
                    f"{curriculum.curriculum_id}/catalog-items",
                    headers={
                        "If-None-Match": '"catalog-items-v1-academic-v1"'
                    },
                )
                assert curriculum_not_modified.status_code == 304

                not_modified = await client.get(
                    "/v1/learning-directory/catalog-items",
                    headers={"If-None-Match": 'W/"catalog-items-v1"'},
                )
                assert not_modified.status_code == 304
                assert not not_modified.content
                assert not_modified.headers["etag"] == '"catalog-items-v1"'

                multi_match = await client.get(
                    "/v1/learning-directory/instructors",
                    headers={"If-None-Match": '"instructors-v0", "instructors-v1"'},
                )
                assert multi_match.status_code == 304

                wildcard = await client.get(
                    "/v1/learning-directory/resources",
                    headers={"If-None-Match": "*"},
                )
                assert wildcard.status_code == 304

                stale = await client.get(
                    "/v1/learning-directory/resources",
                    headers={"If-None-Match": '"resources-v0"'},
                )
                assert stale.status_code == 200
                assert (await client.get("/v1/learning-catalog")).status_code == 404

                schema = (await client.get("/openapi.json")).json()
                for path in (
                    "/v1/learning-directory/catalog-items",
                    "/v1/learning-directory/instructors",
                    "/v1/learning-directory/resources",
                    "/v1/learning-directory/academic-structure",
                ):
                    assert set(schema["paths"][path]["get"]["responses"]) == {
                        "200",
                        "304",
                        "422",
                    }
                assert set(
                    schema["paths"][
                        "/v1/learning-directory/curricula/"
                        "{curriculum_id}/catalog-items"
                    ]["get"]["responses"]
                ) == {"200", "304", "404", "422"}

            modified_curricula = tuple(
                replace(item, catalog_ids=())
                if item.curriculum_id == curriculum.curriculum_id
                else item
                for item in DIRECTORY_MANIFESTS.academic.curricula
            )
            updated_manifest = replace(
                DIRECTORY_MANIFESTS.academic,
                curricula=modified_curricula,
            )
            updated_academic = await bootstrap.reconcile(
                catalog_manifest=DIRECTORY_MANIFESTS.catalog,
                instructor_manifest=DIRECTORY_MANIFESTS.instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=updated_manifest,
            )
            assert updated_academic.academic.version == 2
            assert updated_academic.academic.updated_count == 1
            curriculum_lookup = CurriculumLookupService()
            assert await curriculum_lookup.is_selectable(curriculum.curriculum_id)
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                cleared_catalog = await client.get(
                    f"/v1/learning-directory/curricula/"
                    f"{curriculum.curriculum_id}/catalog-items"
                )
                assert cleared_catalog.status_code == 200
                assert cleared_catalog.headers["etag"] == (
                    '"catalog-items-v1-academic-v2"'
                )
                assert cleared_catalog.json() == []

            restored_academic = await bootstrap.reconcile(
                catalog_manifest=DIRECTORY_MANIFESTS.catalog,
                instructor_manifest=DIRECTORY_MANIFESTS.instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert restored_academic.academic.version == 3
            assert restored_academic.academic.updated_count == 1

            leaf = DIRECTORY_MANIFESTS.catalog[-1]
            renamed_catalog = (
                *DIRECTORY_MANIFESTS.catalog[:-1],
                replace(leaf, name="کاربردهای مشتق"),
            )
            catalog_changed = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=DIRECTORY_MANIFESTS.instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert catalog_changed.catalog.version == 2
            assert catalog_changed.instructors.version == 1
            assert catalog_changed.resources.version == 1

            instructor = DIRECTORY_MANIFESTS.instructors[0]
            changed_instructors = (
                replace(
                    instructor,
                    catalog_ids=(DIRECTORY_MANIFESTS.catalog[0].item_id,),
                ),
            )
            instructor_changed = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=DIRECTORY_MANIFESTS.resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert instructor_changed.catalog.version == 2
            assert instructor_changed.instructors.version == 2
            assert instructor_changed.resources.version == 1
            assert instructor_changed.instructors.updated_count == 1

            resource = DIRECTORY_MANIFESTS.resources[0]
            renamed_resources = (replace(resource, name="MIT OpenCourseWare"),)
            resource_changed = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=renamed_resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert resource_changed.catalog.version == 2
            assert resource_changed.instructors.version == 2
            assert resource_changed.resources.version == 2

            retired = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=(),
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert retired.resources.version == 3
            assert retired.resources.deleted_count == 1
            restored = await bootstrap.reconcile(
                catalog_manifest=renamed_catalog,
                instructor_manifest=changed_instructors,
                resource_manifest=renamed_resources,
                academic_manifest=DIRECTORY_MANIFESTS.academic,
            )
            assert restored.resources.version == 4
            assert restored.resources.restored_count == 1

            invalid_instructor = replace(
                instructor,
                catalog_ids=(domain.CatalogItemId(resource.resource_id),),
            )
            with pytest.raises(domain.InvalidInstructorManifest):
                await bootstrap.reconcile(
                    catalog_manifest=renamed_catalog,
                    instructor_manifest=(invalid_instructor,),
                    resource_manifest=renamed_resources,
                    academic_manifest=DIRECTORY_MANIFESTS.academic,
                )

            concurrent_catalog = (
                *renamed_catalog[:-1],
                replace(leaf, name="کاربرد مشتق پیشرفته"),
            )
            first, second = await asyncio.gather(
                bootstrap.reconcile(
                    catalog_manifest=concurrent_catalog,
                    instructor_manifest=changed_instructors,
                    resource_manifest=renamed_resources,
                    academic_manifest=DIRECTORY_MANIFESTS.academic,
                ),
                bootstrap.reconcile(
                    catalog_manifest=concurrent_catalog,
                    instructor_manifest=changed_instructors,
                    resource_manifest=renamed_resources,
                    academic_manifest=DIRECTORY_MANIFESTS.academic,
                ),
            )
            assert sorted((first.catalog.version, second.catalog.version)) == [3, 3]
            assert sum(result.changed for result in (first, second)) == 1

            async with session_maker() as session:
                state = (
                    await session.execute(
                        text(
                            "SELECT catalog_version, instructor_version, "
                            "resource_version, academic_version "
                            "FROM learning_directory_state "
                            "WHERE singleton_id = 1"
                        )
                    )
                ).one()
                assert tuple(state) == (3, 2, 4, 3)
                assert (
                    await session.scalar(
                        text(
                            "SELECT count(*) FROM information_schema.tables "
                            "WHERE table_name IN "
                            "('learning_catalog_state', 'learning_catalog_items')"
                        )
                    )
                    == 0
                )

                lookup = PostgresCatalogItemLookup()
                math_id = DIRECTORY_MANIFESTS.catalog[0].item_id
                section_id = DIRECTORY_MANIFESTS.catalog[3].item_id

                active_all = await lookup.active_ids(
                    session, frozenset({math_id, section_id})
                )
                assert active_all == frozenset({math_id, section_id})

                active_subjects = await lookup.active_ids(
                    session,
                    frozenset({math_id, section_id}),
                    allowed_types=frozenset({"SUBJECT"}),
                )
                assert active_subjects == frozenset({math_id})

                active_sections = await lookup.active_ids(
                    session,
                    frozenset({math_id, section_id}),
                    allowed_types=frozenset({"SECTION"}),
                )
                assert active_sections == frozenset({section_id})

                curriculum_lookup = CurriculumLookupService()
                assert await curriculum_lookup.is_selectable(
                    curriculum.curriculum_id
                )
        finally:
            app.dependency_overrides.clear()
            await redis_client.aclose()

    asyncio.run(scenario())
