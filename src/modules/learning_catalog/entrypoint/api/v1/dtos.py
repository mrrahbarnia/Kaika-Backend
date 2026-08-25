from typing import Annotated

from pydantic import BaseModel, Field

from .... import domain


class CatalogItemOut(BaseModel):
    id: domain.CatalogItemId
    parent_id: Annotated[
        domain.CatalogItemId | None,
        Field(description="Parent node ID; null identifies a root catalog node."),
    ]
    name: str
