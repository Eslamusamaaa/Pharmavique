"""Which products the rows of an official list concern, read from the real link table."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.catalog.infrastructure.persistence.list_items import SqlAlchemyListItemReader
from pharmavique.shared_kernel.market import Market

pytestmark = pytest.mark.integration

_ROW = text(
    "INSERT INTO catalog.source_list_rows (list_name, row_key, entity_key, cells, detail, facets,"
    " list_page, provenance_source, provenance_source_ref, provenance_snapshot_id,"
    " provenance_trust) VALUES ('dhpc', :key, :key, '[]', '[]', '{}', 0, 's', 'r', 'run',"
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
    " confidence, reason) VALUES ('dhpc', :key, 'SA', :number, :confidence, :reason)"
)


async def test_each_row_gives_the_products_it_concerns_for_sure_or_by_substance(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    links = [
        ("a#1", "1", "matched", "brand and substances named in the letter"),
        ("a#1", "2", "possible", "letter names metformin"),
        ("a#1", "3", "possible", "brand named, substances not confirmed"),
        ("b#2", "3", "possible", "brand named, substances not confirmed"),
    ]
    async with session_factory() as session, session.begin():
        await session.execute(
            text("TRUNCATE catalog.source_list_links, catalog.source_list_rows CASCADE")
        )
        await session.execute(text("DELETE FROM catalog.products WHERE register_number IN "
                                   "('1', '2', '3')"))  # fmt: skip
        for key in ("a#1", "b#2"):
            await session.execute(_ROW, {"key": key})
        for number in ("1", "2", "3"):
            await session.execute(_PRODUCT, {"number": number})
        for key, number, confidence, reason in links:
            await session.execute(
                _LINK,
                {"key": key, "number": number, "confidence": confidence, "reason": reason},
            )

    found = await SqlAlchemyListItemReader(session_factory).products_by_row(Market.SA, "dhpc")

    assert found == {"a#1": ("1", "2")}
