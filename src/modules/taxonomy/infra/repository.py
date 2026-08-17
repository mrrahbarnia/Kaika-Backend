import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.const import DBLock

from .. import domain
from .db_models import CategoryModel


class PostgresCategoryRepository:
    async def add(self, session: AsyncSession, category: domain.Category) -> None:
        await session.execute(
            sa.insert(CategoryModel).values(
                {
                    CategoryModel.id: category.category_id,
                    CategoryModel.name: category.name,
                    CategoryModel.normalized_name: category.normalized_name,
                    CategoryModel.parent_id: category.parent_id,
                    CategoryModel.status: category.status,
                    CategoryModel.created_at: category.created_at,
                    CategoryModel.updated_at: category.updated_at,
                    CategoryModel.archived_at: category.archived_at,
                }
            )
        )

    async def update(
        self, session: AsyncSession, category: domain.Category
    ) -> domain.CategoryId | None:
        stmt = (
            sa.update(CategoryModel)
            .where(CategoryModel.id == category.category_id)
            .values(
                {
                    CategoryModel.name: category.name,
                    CategoryModel.normalized_name: category.normalized_name,
                    CategoryModel.status: category.status,
                    CategoryModel.updated_at: category.updated_at,
                    CategoryModel.archived_at: category.archived_at,
                }
            )
            .returning(CategoryModel.id)
        )

        category_id = await session.scalar(stmt)

        return category_id

    async def get(
        self,
        session: AsyncSession,
        category_id: domain.CategoryId,
        *,
        active_only: bool = False,
        db_lock: DBLock,
    ) -> domain.Category | None:
        statement = (
            sa.select(CategoryModel).where(CategoryModel.id == category_id).limit(1)
        )
        if active_only:
            statement = statement.where(
                CategoryModel.status == domain.CategoryStatus.ACTIVE
            )
        if db_lock.is_active:
            await session.execute(
                sa.select(
                    sa.func.set_config(
                        "lock_timeout",
                        f"{db_lock.timeout_second}s",
                        True,
                    )
                )
            )
            statement = statement.with_for_update(skip_locked=db_lock.skip_locked)

        model = await session.scalar(statement)
        return self._domain(model) if model is not None else None

    async def lock_ancestry(
        self, session: AsyncSession, category_id: domain.CategoryId
    ) -> list[domain.Category]:
        """
        Uses recursive CTE for going upward in the categories tree.
        Root -> Parent -> C
        1. Starts from C
        2. Finds that parent
        3. Finds the root and because the root.parent_id is NULL the loop stops
        """
        ids = list(
            (
                await session.scalars(
                    sa.text(
                        "WITH RECURSIVE ancestry(id, parent_id, depth) AS ("
                        " SELECT id, parent_id, 0"
                        " FROM taxonomy_categories WHERE id = :id"
                        " UNION ALL"
                        " SELECT category.id, category.parent_id, ancestry.depth + 1"
                        " FROM taxonomy_categories AS category"
                        " JOIN ancestry ON category.id = ancestry.parent_id"
                        ") SELECT id FROM ancestry ORDER BY depth DESC"
                    ).bindparams(id=category_id)
                )
            ).all()
        )
        if not ids:
            return []

        position_by_id = {
            ancestor_id: position for position, ancestor_id in enumerate(ids)
        }
        categories = (
            await session.scalars(
                sa.select(CategoryModel)
                .where(CategoryModel.id.in_(ids))
                .order_by(sa.case(position_by_id, value=CategoryModel.id))
                .with_for_update()
            )
        ).all()

        return [self._domain(model) for model in categories]

    async def lock_subtree(
        self, session: AsyncSession, category_id: domain.CategoryId
    ) -> list[domain.Category]:
        """
        Uses recursive CTE for going downward in the categories tree.
        C -> D -> E
        1. Starts from C
        2. Finds that child D
        3. Finds D child which is E
        """
        ids = list(
            (
                await session.scalars(
                    sa.text(
                        "WITH RECURSIVE subtree(id) AS ("
                        " SELECT id FROM taxonomy_categories WHERE id = :id"
                        " UNION ALL"
                        " SELECT category.id FROM taxonomy_categories AS category"
                        " JOIN subtree ON category.parent_id = subtree.id"
                        ") SELECT id FROM subtree"
                    ).bindparams(id=category_id)
                )
            ).all()
        )

        models = list(
            (
                await session.scalars(
                    sa.select(CategoryModel)
                    .where(CategoryModel.id.in_(ids))
                    .order_by(CategoryModel.id)
                    .with_for_update()
                )
            ).all()
        )

        return [self._domain(model) for model in models]

    async def list_children(
        self,
        session: AsyncSession,
        *,
        parent_id: domain.CategoryId | None,
        cursor: tuple[str, domain.CategoryId] | None,
        limit: int,
    ) -> list[domain.Category]:
        statement = sa.select(CategoryModel).where(
            CategoryModel.status == domain.CategoryStatus.ACTIVE
        )

        if parent_id is None:
            statement = statement.where(CategoryModel.parent_id.is_(None))

        else:
            statement = statement.where(CategoryModel.parent_id == parent_id)

        if cursor is not None:
            normalized_name, category_id = cursor
            statement = statement.where(
                sa.tuple_(CategoryModel.normalized_name, CategoryModel.id)
                > (normalized_name, category_id)
            )

        models = (
            await session.scalars(
                statement.order_by(
                    CategoryModel.normalized_name, CategoryModel.id
                ).limit(limit + 1)
            )
        ).all()

        return [self._domain(model) for model in models]

    async def active_ids(
        self, session: AsyncSession, category_ids: frozenset[domain.CategoryId]
    ) -> frozenset[domain.CategoryId]:
        ids = await session.scalars(
            sa.select(CategoryModel.id).where(
                CategoryModel.id.in_(category_ids),
                CategoryModel.status == domain.CategoryStatus.ACTIVE,
            )
        )
        return frozenset(ids.all())

    async def parents_with_active_children(
        self, session: AsyncSession, parent_ids: frozenset[domain.CategoryId]
    ) -> frozenset[domain.CategoryId]:
        if not parent_ids:
            return frozenset()

        ids = await session.scalars(
            sa.select(CategoryModel.parent_id)
            .where(
                CategoryModel.parent_id.in_(parent_ids),
                CategoryModel.status == domain.CategoryStatus.ACTIVE,
            )
            .distinct()
        )

        return frozenset(parent_id for parent_id in ids.all() if parent_id is not None)

    @staticmethod
    def _domain(model: CategoryModel) -> domain.Category:
        return domain.Category.rehydrate(
            category_id=domain.CategoryId(model.id),
            name=model.name,
            normalized_name=model.normalized_name,
            parent_id=domain.CategoryId(model.parent_id)
            if model.parent_id is not None
            else None,
            status=domain.CategoryStatus(model.status),
            created_at=model.created_at,
            updated_at=model.updated_at,
            archived_at=model.archived_at,
        )
