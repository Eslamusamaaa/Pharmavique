"""The assistant's search facts: a typed strength matches the registered strength, and a longer
name of the same brand (PLUS, AMLO) is never taken for the product asked about."""

import asyncio
import dataclasses
import time
from collections.abc import Sequence
from typing import Any, cast

from pharmavique.bootstrap.assistant_facts import ContractDrugFacts
from pharmavique.catalog.contracts.queries import IngredientDetail, ProductCard, ProductDetails
from pharmavique.search.contracts.queries import SearchMatch, SearchResult
from pharmavique.shared_kernel.market import Market


def card(number: str, name_en: str, name_ar: str) -> ProductCard:
    return ProductCard(
        market=Market.SA,
        register_number=number,
        trade_name_en=name_en,
        trade_name_ar=name_ar,
        ingredient_names=("BISOPROLOL FUMARATE",),
        dosage_form_en="Film-coated tablet",
        dosage_form_ar=None,
        marketing_company=None,
        manufacturers=(),
        atc_codes=(),
        listing_status="listed",
        authorization_status=None,
        marketing_status=None,
    )


# Real SFDA rows: plain CONCOR has no strength in its name; CONCOR 5 PLUS is another product.
CARDS = {
    "plus": card("plus", "CONCOR 5 PLUS F.C. TABLETS", "كونكور 5 بلوس"),
    "five": card("five", "CONCOR", "كونكور"),
    "ten": card("ten", "CONCOR", "كونكور"),
}
STRENGTH = {"plus": ("5", "12.5"), "five": ("5",), "ten": ("10",)}


class Search:
    async def search(self, query: Any) -> SearchResult:
        return SearchResult(tuple(SearchMatch(Market.SA, n, 0.5, False, ()) for n in CARDS))


class Catalog:
    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(CARDS[n] for n in register_numbers)


class Details:
    async def get_details(self, market: Market, register_number: str) -> ProductDetails:
        lines = tuple(IngredientDetail("BISOPROLOL", s, "mg") for s in STRENGTH[register_number])
        return dataclasses.replace(_template(), card=CARDS[register_number], ingredients=lines)


def _template() -> ProductDetails:
    return ProductDetails(
        card=CARDS["five"],
        ingredients=(),
        route_en=None,
        route_ar=None,
        package_type=None,
        package_size=None,
        legal_status=None,
        distribution_site=None,
        shelf_life=None,
        storage_en=None,
        storage_ar=None,
        marketing_company_country=None,
        manufacturers=(),
        price=None,
        source="sfda",
        source_ref="https://www.sfda.gov.sa/en/x",
        fetched_at=None,
        trust="official",
    )


async def test_a_typed_strength_picks_the_product_with_that_registered_strength() -> None:
    nothing = cast(Any, None)
    facts = ContractDrugFacts(
        Search(), cast(Any, Catalog()), cast(Any, Details()), nothing, nothing
    )

    rows = await facts.search_drugs("كونكور 5", 8)

    assert {r["register_number"]: r["name_match"] for r in rows} == {
        "plus": "longer_name",
        "five": "exact",
        "ten": "similar_name_only",
    }
    assert next(r for r in rows if r["register_number"] == "five")["strengths"] == [
        "BISOPROLOL 5 mg"
    ]


async def test_an_arabic_article_or_preposition_before_the_name_still_matches_it() -> None:
    # People write the brand with the article or a preposition joined to it: "الكونكور",
    # "للكونكور", "بالكونكور", "والكونكور". It is still the product's own name, not a look-alike.
    nothing = cast(Any, None)
    facts = ContractDrugFacts(
        Search(), cast(Any, Catalog()), cast(Any, Details()), nothing, nothing
    )

    for typed in ("الكونكور", "للكونكور", "بالكونكور", "والكونكور", "فالكونكور", "كالكونكور"):
        rows = await facts.search_drugs(typed, 8)
        matches = {r["register_number"]: r["name_match"] for r in rows}
        assert matches["five"] == "exact", typed
        assert matches["plus"] == "longer_name", typed


class SlowDetails(Details):
    async def get_details(self, market: Market, register_number: str) -> ProductDetails:
        await asyncio.sleep(0.2)
        return await super().get_details(market, register_number)


async def test_the_strengths_of_the_found_products_are_read_together() -> None:
    # assistant speed plan D18: three products read one after another took three round trips
    nothing = cast(Any, None)
    facts = ContractDrugFacts(
        Search(), cast(Any, Catalog()), cast(Any, SlowDetails()), nothing, nothing
    )

    started = time.perf_counter()
    rows = await facts.search_drugs("كونكور 5", 8)

    assert time.perf_counter() - started < 0.5  # one round, not three (0.6 s)
    assert [r["register_number"] for r in rows] == ["plus", "five", "ten"]
