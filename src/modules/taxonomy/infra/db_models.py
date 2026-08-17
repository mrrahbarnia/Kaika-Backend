from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from ..domain import CategoryId, CategoryStatus


class CategoryModel(BaseModel):
    __tablename__ = "taxonomy_categories"
    __table_args__ = (
        sa.CheckConstraint(
            "(status = 'ACTIVE' AND archived_at IS NULL) OR "
            "(status = 'ARCHIVED' AND archived_at IS NOT NULL)",
            name="ck_taxonomy_category_lifecycle",
        ),
        sa.Index(
            "uq_taxonomy_category_sibling_name",
            "parent_id",
            "normalized_name",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: so.Mapped[CategoryId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    normalized_name: so.Mapped[str] = so.mapped_column(sa.String(255))
    parent_id: so.Mapped[CategoryId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("taxonomy_categories.id", ondelete="RESTRICT"),
        index=True,
    )
    status: so.Mapped[CategoryStatus] = so.mapped_column(
        sa.Enum(CategoryStatus),
        index=True,
    )
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    archived_at: so.Mapped[datetime | None]
