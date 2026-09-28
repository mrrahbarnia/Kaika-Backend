from uuid import UUID

from .catalog import CatalogManifestItem
from .instructor import InstructorManifestItem
from .resource import ResourceManifestItem
from .types import CatalogItemId, CatalogItemType, InstructorId, ResourceId

MATHEMATICS_ID = CatalogItemId(UUID("01a03939-58c4-7305-9dba-dea380ee961d"))
GRADE_ELEVEN_MATHEMATICS_ID = CatalogItemId(
    UUID("01a03939-58c5-79f6-abcf-c421d7291dff")
)
FUNCTION_ID = CatalogItemId(UUID("01a03939-58c6-7759-90e6-3bc11fb7bebc"))
TRIGONOMETRY_ID = CatalogItemId(UUID("01a03939-58c7-7257-96e4-0231a4d76c20"))
DERIVATIVE_ID = CatalogItemId(UUID("01a03939-58c8-7f68-9fa4-869237f1c4d8"))
DERIVATIVE_DEFINITION_ID = CatalogItemId(UUID("01a03939-58c9-7182-8113-970d45957c32"))
DERIVATIVE_RULES_ID = CatalogItemId(UUID("01a03939-58ca-7a31-9d81-db70b1da5cdd"))
DERIVATIVE_APPLICATION_ID = CatalogItemId(UUID("01a03939-58cb-7c7d-a041-b041f644d108"))

CATALOG_ITEM_MANIFEST: tuple[CatalogManifestItem, ...] = (
    CatalogManifestItem(
        item_id=MATHEMATICS_ID,
        parent_id=None,
        name="ریاضی",
        item_type=CatalogItemType.SUBJECT,
    ),
    CatalogManifestItem(
        item_id=GRADE_ELEVEN_MATHEMATICS_ID,
        parent_id=MATHEMATICS_ID,
        name="ریاضی یازدهم",
        item_type=CatalogItemType.COURSE,
    ),
    CatalogManifestItem(
        item_id=FUNCTION_ID,
        parent_id=GRADE_ELEVEN_MATHEMATICS_ID,
        name="تابع",
        item_type=CatalogItemType.SECTION,
    ),
    CatalogManifestItem(
        item_id=TRIGONOMETRY_ID,
        parent_id=GRADE_ELEVEN_MATHEMATICS_ID,
        name="مثلثات",
        item_type=CatalogItemType.SECTION,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_ID,
        parent_id=GRADE_ELEVEN_MATHEMATICS_ID,
        name="مشتق",
        item_type=CatalogItemType.SECTION,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_DEFINITION_ID,
        parent_id=DERIVATIVE_ID,
        name="تعریف مشتق",
        item_type=CatalogItemType.SUBTOPIC,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_RULES_ID,
        parent_id=DERIVATIVE_ID,
        name="قواعد مشتق",
        item_type=CatalogItemType.SUBTOPIC,
    ),
    CatalogManifestItem(
        item_id=DERIVATIVE_APPLICATION_ID,
        parent_id=DERIVATIVE_ID,
        name="کاربرد مشتق",
        item_type=CatalogItemType.SUBTOPIC,
    ),
)

SAMPLE_TEACHER_ID = InstructorId(UUID("01a048d1-b2dc-7192-9f1f-dbb249392980"))
MAZ_RESOURCE_ID = ResourceId(UUID("01a048d1-b2dd-7076-86eb-02c7141157cd"))
GHALAMCHI_RESOURCE_ID = ResourceId(UUID("01a048d1-b2dd-7076-86eb-02c7142357cd"))
GAJ_RESOURCE_ID = ResourceId(UUID("01a048d1-b2dd-7054-86eb-02c7141157cd"))


INSTRUCTOR_MANIFEST: tuple[InstructorManifestItem, ...] = (
    InstructorManifestItem(
        instructor_id=SAMPLE_TEACHER_ID,
        name="استاد کیانی",
        catalog_ids=(MATHEMATICS_ID, DERIVATIVE_ID),
    ),
)

RESOURCE_MANIFEST: tuple[ResourceManifestItem, ...] = (
    ResourceManifestItem(resource_id=MAZ_RESOURCE_ID, name="ماز"),
    ResourceManifestItem(resource_id=GHALAMCHI_RESOURCE_ID, name="قلم چی"),
    ResourceManifestItem(resource_id=GAJ_RESOURCE_ID, name="گاج"),
)
