from pydantic import BaseModel

from .... import domain


class CatalogItemOut(BaseModel):
    id: domain.CatalogItemId
    parent_id: domain.CatalogItemId | None
    name: str
