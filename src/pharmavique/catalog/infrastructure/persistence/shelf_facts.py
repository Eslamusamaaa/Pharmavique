"""Official-list rows and price changes for many products in one query each (a whole shelf)."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.catalog.contracts.queries import ListItem, PriceChange, PriceDetail
from pharmavique.catalog.infrastructure.persistence.list_items import list_item
from pharmavique.catalog.infrastructure.persistence.models import (
    SourceListLinkRow,
    SourceListRowRow,
)
from pharmavique.shared_kernel.market import Market

# The newest price of each product next to the one before it, as `price_changes.last_change` reads
# them one product at a time. The same price recorded again is not a change.
_CHANGED = text(
    """
    WITH ordered AS (
      SELECT register_number, amount, currency_code, currency_basis, effective_from,
             lead(amount) OVER newest AS old_amount,
             lead(currency_code) OVER newest AS old_code,
             lead(currency_basis) OVER newest AS old_basis,
             row_number() OVER newest AS position,
             count(*) OVER (PARTITION BY register_number) AS prices
      FROM catalog.price_history
      WHERE market = :market AND register_number = ANY(CAST(:numbers AS text[]))
      WINDOW newest AS (PARTITION BY register_number ORDER BY effective_from DESC, id DESC)
    )
    SELECT * FROM ordered
    WHERE position = 1 AND prices > 1 AND effective_from >= :since
      AND (amount, currency_code) IS DISTINCT FROM (old_amount, old_code)
    """
)


class SqlAlchemyShelfFactsReader:
    """Implements `CatalogShelfFacts`."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list_items_by_product(
        self, market: Market, register_numbers: Sequence[str], list_names: Sequence[str]
    ) -> dict[str, tuple[ListItem, ...]]:
        if not register_numbers or not list_names:
            return {}
        statement = (
            select(SourceListRowRow, SourceListLinkRow)
            .join(
                SourceListLinkRow,
                (SourceListLinkRow.list_name == SourceListRowRow.list_name)
                & (SourceListLinkRow.row_key == SourceListRowRow.row_key),
            )
            .where(
                SourceListLinkRow.market == market.value,
                SourceListLinkRow.register_number.in_(register_numbers),
                SourceListRowRow.list_name.in_(list_names),
            )
            .order_by(
                SourceListLinkRow.confidence,  # "matched" sorts before "possible"
                SourceListRowRow.list_name,
                SourceListRowRow.row_key,
            )
        )
        async with self._session_factory() as session:
            found = (await session.execute(statement)).all()
        by_product: dict[str, list[ListItem]] = {}
        for row, link in found:
            by_product.setdefault(link.register_number, []).append(list_item(row, link))
        return {number: tuple(items) for number, items in by_product.items()}

    async def price_changes(
        self, market: Market, register_numbers: Sequence[str], since: datetime
    ) -> dict[str, PriceChange]:
        if not register_numbers:
            return {}
        async with self._session_factory() as session:
            rows = await session.execute(
                _CHANGED,
                {"market": market.value, "numbers": list(register_numbers), "since": since},
            )
            return {
                r.register_number: PriceChange(
                    old=PriceDetail(r.old_amount, r.old_code, r.old_basis),
                    new=PriceDetail(r.amount, r.currency_code, r.currency_basis),
                    changed_at=r.effective_from,
                )
                for r in rows
            }
