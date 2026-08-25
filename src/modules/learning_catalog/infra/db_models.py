from datetime import datetime

import sqlalchemy as sa
import sqlalchemy.orm as so

from src.shared.infra import BaseModel

from .. import domain


class LearningCatalogItemModel(BaseModel):
    __tablename__ = "learning_catalog_items"
    __table_args__ = (
        sa.CheckConstraint(
            "(is_active AND deleted_at IS NULL) OR "
            "(NOT is_active AND deleted_at IS NOT NULL)",
            name="ck_learning_catalog_item_lifecycle",
        ),
    )

    id: so.Mapped[domain.CatalogItemId] = so.mapped_column(
        sa.Uuid(as_uuid=True), primary_key=True
    )
    parent_id: so.Mapped[domain.CatalogItemId | None] = so.mapped_column(
        sa.Uuid(as_uuid=True),
        sa.ForeignKey("learning_catalog_items.id", ondelete="RESTRICT"),
        index=True,
    )
    name: so.Mapped[str] = so.mapped_column(sa.String(255))
    is_active: so.Mapped[bool]
    created_at: so.Mapped[datetime]
    updated_at: so.Mapped[datetime]
    deleted_at: so.Mapped[datetime | None]


class LearningCatalogStateModel(BaseModel):
    __tablename__ = "learning_catalog_state"
    __table_args__ = (
        sa.CheckConstraint("singleton_id = 1", name="ck_learning_catalog_singleton"),
        sa.CheckConstraint("version >= 0", name="ck_learning_catalog_version"),
    )

    singleton_id: so.Mapped[int] = so.mapped_column(primary_key=True)
    version: so.Mapped[int] = so.mapped_column(sa.BigInteger())
    updated_at: so.Mapped[datetime]
