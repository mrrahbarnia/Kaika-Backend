from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain


class CatalogItemOut(BaseModel):
    """One node in the flat learning-catalog hierarchy."""

    id: Annotated[
        domain.CatalogItemId,
        Field(
            description="Stable catalog node identifier.",
            examples=["01a03939-58c5-79f6-abcf-c421d7291dff"],
        ),
    ]
    parent_id: Annotated[
        domain.CatalogItemId | None,
        Field(
            description=(
                "Parent node identifier; null identifies a root node. Build the "
                "hierarchy by matching this value to another item's id."
            ),
            examples=["01a03939-58c4-7305-9dba-dea380ee961d"],
        ),
    ]
    name: Annotated[
        str,
        Field(
            description="Localized display label; do not use it as a stable key.",
            examples=["ریاضی یازدهم"],
        ),
    ]
    item_type: Annotated[
        domain.CatalogItemType,
        Field(
            description=(
                "Stable lowercase node kind used by clients to choose presentation "
                "and navigation behavior."
            ),
            examples=[domain.CatalogItemType.COURSE],
        ),
    ]


class InstructorOut(BaseModel):
    id: domain.InstructorId
    name: str
    catalog_ids: tuple[domain.CatalogItemId, ...]


class ResourceOut(BaseModel):
    id: domain.ResourceId
    name: str


class CurriculumOptionOut(BaseModel):
    """A selectable curriculum for one grade."""

    id: Annotated[
        domain.CurriculumId,
        Field(
            description=(
                "Stable curriculum identifier representing one valid grade and "
                "academic-track combination."
            ),
            examples=["0199a000-0000-7000-8000-000000000403"],
        ),
    ]
    track_id: Annotated[
        domain.AcademicTrackId | None,
        Field(
            description=(
                "Referenced academic-track identifier. It is null for grades 1–9, "
                "which do not have track-specific curricula."
            ),
            examples=["0199a000-0000-7000-8000-000000000101"],
        ),
    ]


class GradeOut(BaseModel):
    """A school grade and its valid curriculum selections."""

    id: Annotated[
        domain.GradeId,
        Field(
            description="Stable grade identifier.",
            examples=["0199a000-0000-7000-8000-000000000211"],
        ),
    ]
    code: Annotated[
        str,
        Field(
            description="Stable machine-readable grade key.",
            examples=["grade_11"],
        ),
    ]
    name: Annotated[
        str,
        Field(description="Localized grade display name.", examples=["یازدهم"]),
    ]
    ordinal: Annotated[
        int,
        Field(
            description="One-based grade number in the national school sequence.",
            examples=[11],
        ),
    ]
    curricula: Annotated[
        tuple[CurriculumOptionOut, ...],
        Field(
            description=(
                "Valid curriculum choices for this grade, ordered by academic-track "
                "display order. Grades 1–9 contain one choice with a null track_id; "
                "grades 10–12 contain one choice per supported track."
            )
        ),
    ]


class EducationStageOut(BaseModel):
    """An ordered education stage containing its active grades."""

    id: Annotated[
        domain.EducationStageId,
        Field(
            description="Stable education-stage identifier.",
            examples=["0199a000-0000-7000-8000-000000000003"],
        ),
    ]
    code: Annotated[
        domain.EducationStageCode,
        Field(
            description="Stable lowercase education-stage key.",
            examples=[domain.EducationStageCode.UPPER_SECONDARY],
        ),
    ]
    name: Annotated[
        str,
        Field(
            description="Localized education-stage display name.",
            examples=["متوسطه دوم"],
        ),
    ]
    grades: Annotated[
        tuple[GradeOut, ...],
        Field(description="Active grades in ascending configured school order."),
    ]


class AcademicTrackOut(BaseModel):
    """An academic track available to upper-secondary grades."""

    id: Annotated[
        domain.AcademicTrackId,
        Field(
            description=(
                "Stable track identifier referenced by curriculum track_id values."
            ),
            examples=["0199a000-0000-7000-8000-000000000101"],
        ),
    ]
    code: Annotated[
        domain.AcademicTrackCode,
        Field(
            description="Stable lowercase academic-track key.",
            examples=[domain.AcademicTrackCode.MATHEMATICS],
        ),
    ]
    name: Annotated[
        str,
        Field(description="Localized academic-track display name.", examples=["ریاضی"]),
    ]


class AcademicStructureOut(BaseModel):
    """Complete active academic structure used to populate curriculum selection."""

    manifest_revision: Annotated[
        int,
        Field(
            description=(
                "Manually maintained revision of the bundled reference manifest. "
                "Clients may compare it with their bundled revision to detect drift; "
                "it is distinct from the dataset version carried by the ETag."
            ),
            examples=[1],
        ),
    ]
    stages: Annotated[
        tuple[EducationStageOut, ...],
        Field(
            description=(
                "All active education stages in configured display order, with "
                "their grades and selectable curricula nested beneath them."
            )
        ),
    ]
    tracks: Annotated[
        tuple[AcademicTrackOut, ...],
        Field(
            description=(
                "All active academic-track definitions in configured display order."
            )
        ),
    ]
