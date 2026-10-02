from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from .. import domain


class LearningDirectoryStateModel(BaseModel):
    __tablename__ = "learning_directory_state"
    __table_args__ = (
        sa.CheckConstraint("singleton_id = 1", name="ck_learning_directory_singleton"),
        sa.CheckConstraint(
            "catalog_version >= 0", name="ck_learning_directory_catalog_version"
        ),
        sa.CheckConstraint(
            "instructor_version >= 0",
            name="ck_learning_directory_instructor_version",
        ),
        sa.CheckConstraint(
            "resource_version >= 0", name="ck_learning_directory_resource_version"
        ),
        sa.CheckConstraint(
            "academic_version >= 0", name="ck_learning_directory_academic_version"
        ),
    )

    singleton_id: so.Mapped[int] = so.mapped_column(primary_key=True)
    catalog_version: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    instructor_version: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    resource_version: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    academic_version: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    updated_at: so.Mapped[datetime]


class CatalogItemModel(BaseModel):
    __tablename__ = "learning_directory_catalog_items"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_catalog_item_lifecycle",
        ),
        sa.Index(
            "ix_learning_directory_catalog_items_type_active",
            "item_type",
            "is_active",
        ),
    )

    id: so.Mapped[domain.CatalogItemId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    parent_id: so.Mapped[domain.CatalogItemId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_catalog_items.id", ondelete="RESTRICT"),
        index=True,
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    item_type: so.Mapped[domain.CatalogItemType] = so.mapped_column(
        sa.Enum(domain.CatalogItemType),
        index=True,
    )
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class InstructorModel(BaseModel):
    __tablename__ = "learning_directory_instructors"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_instructor_lifecycle",
        ),
    )

    id: so.Mapped[domain.InstructorId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class InstructorCatalogItemModel(BaseModel):
    __tablename__ = "learning_directory_instructor_catalog_items"

    instructor_id: so.Mapped[domain.InstructorId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_instructors.id", ondelete="CASCADE"),
        primary_key=True,
    )
    catalog_id: so.Mapped[domain.CatalogItemId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_catalog_items.id", ondelete="RESTRICT"),
        primary_key=True,
    )


class ResourceModel(BaseModel):
    __tablename__ = "learning_directory_resources"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_resource_lifecycle",
        ),
    )

    id: so.Mapped[domain.ResourceId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class EducationStageModel(BaseModel):
    __tablename__ = "learning_directory_education_stages"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_education_stage_lifecycle",
        ),
        sa.UniqueConstraint("code", name="uq_learning_directory_education_stage_code"),
        sa.UniqueConstraint(
            "position", name="uq_learning_directory_education_stage_position"
        ),
    )

    id: so.Mapped[domain.EducationStageId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    code: so.Mapped[domain.EducationStageCode] = so.mapped_column(
        sa.Enum(domain.EducationStageCode)
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(100))
    position: so.Mapped[int]
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class GradeModel(BaseModel):
    __tablename__ = "learning_directory_grades"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_grade_lifecycle",
        ),
        sa.CheckConstraint(
            "ordinal BETWEEN 1 AND 12", name="ck_learning_directory_grade_ordinal"
        ),
        sa.UniqueConstraint("code", name="uq_learning_directory_grade_code"),
        sa.UniqueConstraint("ordinal", name="uq_learning_directory_grade_ordinal"),
        sa.UniqueConstraint("position", name="uq_learning_directory_grade_position"),
    )

    id: so.Mapped[domain.GradeId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    stage_id: so.Mapped[domain.EducationStageId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_education_stages.id", ondelete="RESTRICT"),
        index=True,
    )
    code: so.Mapped[str] = so.mapped_column(sa.String(32))
    name: so.Mapped[str] = so.mapped_column(sa.String(100))
    ordinal: so.Mapped[int]
    position: so.Mapped[int]
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class AcademicTrackModel(BaseModel):
    __tablename__ = "learning_directory_academic_tracks"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_academic_track_lifecycle",
        ),
        sa.UniqueConstraint("code", name="uq_learning_directory_academic_track_code"),
        sa.UniqueConstraint(
            "position", name="uq_learning_directory_academic_track_position"
        ),
    )

    id: so.Mapped[domain.AcademicTrackId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    code: so.Mapped[domain.AcademicTrackCode] = so.mapped_column(
        sa.Enum(domain.AcademicTrackCode)
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(100))
    position: so.Mapped[int]
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class CurriculumModel(BaseModel):
    __tablename__ = "learning_directory_curricula"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_directory_curriculum_lifecycle",
        ),
        sa.UniqueConstraint(
            "grade_id",
            "track_id",
            name="uq_learning_directory_curriculum_combination",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: so.Mapped[domain.CurriculumId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    grade_id: so.Mapped[domain.GradeId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_grades.id", ondelete="RESTRICT"),
        index=True,
    )
    track_id: so.Mapped[domain.AcademicTrackId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_academic_tracks.id", ondelete="RESTRICT"),
        index=True,
    )
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class CurriculumCatalogItemModel(BaseModel):
    __tablename__ = "learning_directory_curriculum_catalog_items"

    curriculum_id: so.Mapped[domain.CurriculumId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_curricula.id", ondelete="CASCADE"),
        primary_key=True,
    )
    catalog_id: so.Mapped[domain.CatalogItemId] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_directory_catalog_items.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )
