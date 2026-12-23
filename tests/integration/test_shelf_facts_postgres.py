"""List rows and price changes for a whole shelf, read from the real tables in one query each."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.catalog.infrastructure.persistence.list_items import SqlAlchemyListItemReader
from pharmavique.catalog.infrastructure.persistence.price_changes import SqlAlchemyPriceChangeReader
from pharmavique.catalog.infrastructure.persistence.shelf_facts import SqlAlchemyShelfFactsReader
from pharmavique.shared_kernel.market import Market

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 1, tzinfo=UTC)
NUMBERS = ("s1", "s2", "s3", "s4")

_ROW = text(
    "INSERT INTO catalog.source_list_rows (list_name, row_key, entity_key, cells, detail, facets,"
    " list_page, provenance_source, provenance_source_ref, provenance_snapshot_id,"
    " provenance_trust) VALUES (:list, :key, :key, '[]', '[]', '{}', 0, 's', 'r', 'run',"
    " 'official')"
)
_PRODUCT = text(
    "INSERT INTO catalog.products (market, register_number, version, listing_status,"
    " status_changed_at, last_seen_at, provenance_source, provenance_source_ref,"
    " provenance_fetched_at, provenance_snapshot_id, provenance_trust, data) VALUES"
    " ('SA', :number, 1, 'listed', now(), now(), 's', 'r', now(), 'run', 'official', '{}')"
)
_LINK = text(
    "INSERT INTO catalog.source_list_links (list_name, row_key, market, register_number,"
    " confidence, reason) VALUES (:list, :key, 'SA', :number, :confidence, 'x')"
)
_PRICE = text(
    "INSERT INTO catalog.price_history (market, register_number, amount, currency_code,"
    " currency_basis, effective_from, provenance_source, provenance_source_ref,"
    " provenance_fetched_at, provenance_snapshot_id, provenance_trust) VALUES"
    " ('SA', :number, :amount, 'SAR', 'owner_assumption', :at, 's', 'r', now(), 'run',"
    " 'official')"
)


@pytest.fixture
async def filled(
    session_factory: async_sessionmaker[AsyncSession],
) -> async_sessionmaker[AsyncSession]:
    links = [
        ("drug-shortage", "a", "s1", "possible"),
        ("dhpc", "b", "s1", "matched"),
        ("dhpc", "b", "s2", "matched"),
        ("rmm", "c", "s2", "matched"),  # a list nobody asked for
    ]
    prices = [
        ("s1", "10", 100),
        ("s1", "12", 5),  # changed five days ago
        ("s2", "10", 100),
        ("s2", "11", 60),  # changed before the period
        ("s3", "10", 5),  # its first price is not a change
        ("s4", "10", 100),
        ("s4", "10", 5),  # the same price recorded again
    ]
    async with session_factory() as session, session.begin():
        await session.execute(
            text("TRUNCATE catalog.source_list_links, catalog.source_list_rows CASCADE")
        )
        for table in ("price_history", "products"):
            await session.execute(
                text(f"DELETE FROM catalog.{table} WHERE register_number = ANY(:numbers)"),  # noqa: S608
                {"numbers": list(NUMBERS)},
            )
        for name, key in (("drug-shortage", "a"), ("dhpc", "b"), ("rmm", "c")):
            await session.execute(_ROW, {"list": name, "key": key})
        for number in NUMBERS:
            await session.execute(_PRODUCT, {"number": number})
        for name, key, number, confidence in links:
            await session.execute(
                _LINK, {"list": name, "key": key, "number": number, "confidence": confidence}
            )
        for number, amount, days in prices:
            await session.execute(
                _PRICE,
                {"number": number, "amount": Decimal(amount), "at": NOW - timedelta(days=days)},
            )
    return session_factory


async def test_the_rows_of_many_products_are_the_rows_each_one_has(
    filled: async_sessionmaker[AsyncSession],
) -> None:
    lists = ("drug-shortage", "dhpc")
    found = await SqlAlchemyShelfFactsReader(filled).list_items_by_product(
        Market.SA, NUMBERS, lists
    )

    assert set(found) == {"s1", "s2"}
    one_by_one = SqlAlchemyListItemReader(filled)
    for number, items in found.items():
        assert items == await one_by_one.list_items(Market.SA, number, lists)
    assert [i.list_name for i in found["s1"]] == ["dhpc", "drug-shortage"]  # sure links first


async def test_only_a_real_change_inside_the_period_is_a_price_change(
    filled: async_sessionmaker[AsyncSession],
) -> None:
    reader = SqlAlchemyShelfFactsReader(filled)
    found = await reader.price_changes(Market.SA, NUMBERS, NOW - timedelta(days=30))

    assert set(found) == {"s1"}
    assert (found["s1"].old.amount, found["s1"].new.amount) == (Decimal("10"), Decimal("12"))
    one_by_one = SqlAlchemyPriceChangeReader(filled)
    last = await one_by_one.last_change(Market.SA, "s1")
    assert last is not None
    assert (last.old_amount, last.new_amount) == (found["s1"].old.amount, found["s1"].new.amount)
    assert last.changed_at == found["s1"].changed_at
    assert await one_by_one.last_change(Market.SA, "s4") is None  # agreed in both readers
    assert await reader.price_changes(Market.SA, [], NOW) == {}
    assert await reader.list_items_by_product(Market.SA, [], ("dhpc",)) == {}
