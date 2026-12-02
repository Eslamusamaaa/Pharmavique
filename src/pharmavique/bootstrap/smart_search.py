"""The smart search's adapters over other contexts (composition root): product facts from the
catalog's cards, and the web from the assistant's health-site search."""

from collections.abc import Sequence
from typing import Any

from pharmavique.catalog.contracts.queries import CatalogQueries
from pharmavique.search.domain.smart import ProductFacts
from pharmavique.shared_kernel.market import Market


class CatalogProductFacts:
    """Implements `ProductFactsReader` over the catalog's published cards."""

    def __init__(self, catalog: CatalogQueries) -> None:
        self._catalog = catalog

    async def facts(self, market: Market, register_numbers: list[str]) -> list[ProductFacts]:
        cards = await self._catalog.get_cards(market, register_numbers)
        return [
            ProductFacts(
                card.register_number,
                card.trade_name_en,
                card.trade_name_ar,
                tuple(card.ingredient_names),
                card.dosage_form_en,
            )
            for card in cards
        ]


class HealthSiteLookup:
    """Implements `WebLookup` over a web search limited to health sites. A provider that fails
    gives no pages: the model is told the web is not available, and nothing is invented."""

    def __init__(self, web: Any) -> None:
        self._web = web

    async def lookup(self, query: str, limit: int) -> list[dict[str, str]]:
        try:
            pages: Sequence[dict[str, Any]] = await self._web.search(query, limit)
        except Exception:
            return []
        return [
            {
                "title": str(p.get("title") or ""),
                "url": str(p.get("url") or ""),
                "snippet": str(p.get("snippet") or ""),
            }
            for p in pages
        ]
