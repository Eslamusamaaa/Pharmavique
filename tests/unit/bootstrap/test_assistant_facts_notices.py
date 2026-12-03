"""A product's details carry the SFDA safety notices linked to it, as facts with their source.

Evaluation report 2026-12-03, root cause C: RMM and safety-labeling rows are facts about a product
("Risk: DRESS, approved 2025-02-17"), not passages a search by meaning finds. They are returned
with the product, as the shortage rows are, each saying whether it concerns this product or its
active ingredient; a row that may concern another brand or substance is left out.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, cast

from pharmavique.bootstrap.assistant_facts import MAX_NOTICES, ContractDrugFacts
from pharmavique.catalog.contracts.queries import (
    IngredientDetail,
    ListItem,
    ProductCard,
    ProductDetails,
)
from pharmavique.shared_kernel.market import Market

PRODUCT = ProductDetails(
    card=ProductCard(
        market=Market.SA,
        register_number="1",
        trade_name_en="DRUG 1",
        trade_name_ar=None,
        ingredient_names=("AMOXICILLIN",),
        dosage_form_en="Tablet",
        dosage_form_ar=None,
        marketing_company=None,
        manufacturers=(),
        atc_codes=(),
        listing_status="listed",
        authorization_status=None,
        marketing_status=None,
    ),
    ingredients=(IngredientDetail("AMOXICILLIN", "875", "mg"),),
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
    source="sfda-drugs-list-web",
    source_ref="https://www.sfda.gov.sa/en/x",
    fetched_at=datetime(2026, 11, 17, tzinfo=UTC),
    trust="official",
)


def notice(list_name: str, scope: str, *pairs: tuple[str, str]) -> ListItem:
    return ListItem(
        list_name=list_name,
        confidence="matched" if scope == "product" else "possible",
        reason="x",
        cells=pairs,
        detail=(),
        facets=(),
        link=None,
        source_ref=f"https://www.sfda.gov.sa/{list_name}",
        fetched_at=datetime(2026, 11, 23, tzinfo=UTC),
        trust="official",
        scope=scope,
    )


class Details:
    async def get_details(self, market: Market, register_number: str) -> Any:
        return PRODUCT if register_number == "1" else None


class Notices:
    def __init__(self, *items: ListItem) -> None:
        self.items = items
        self.lists: tuple[str, ...] = ()

    async def list_items(
        self, market: Market, register_number: str, list_names: Sequence[str]
    ) -> tuple[ListItem, ...]:
        self.lists = tuple(list_names)
        return self.items


def facts(notices: Notices | None) -> ContractDrugFacts:
    nothing = cast(Any, None)
    details = cast(Any, Details())
    return ContractDrugFacts(nothing, nothing, details, nothing, nothing, list_items=notices)


async def test_notices_about_the_product_and_its_ingredient_come_with_the_details() -> None:
    notices = Notices(
        notice("rmm", "product", ("Brand name", "DRUG 1"), ("Risk", "DRESS")),
        notice("safety-alert", "substance", ("Title", "Amoxicillin and rash"), ("#", "3")),
        notice("dhpc", "uncertain", ("Title", "Another brand")),
    )

    found = await facts(notices).drug_details("1")

    assert found is not None
    assert found["sfda_notices"] == [
        {
            "list": "rmm",
            "about": "this product",
            "facts": {"Brand name": "DRUG 1", "Risk": "DRESS"},
            "source_ref": "https://www.sfda.gov.sa/rmm",
        },
        {
            "list": "safety-alert",
            "about": "its active ingredient",
            "facts": {"Title": "Amoxicillin and rash"},
            "source_ref": "https://www.sfda.gov.sa/safety-alert",
        },
    ]
    assert set(notices.lists) == {
        "rmm",
        "safety-labeling",
        "dhpc",
        "safety-alert",
        "drugs-circulars",
    }


async def test_notices_about_this_product_come_first_and_their_number_is_capped() -> None:
    many = [notice("safety-alert", "substance", ("Title", f"alert {n}")) for n in range(20)]
    notices = Notices(*many, notice("rmm", "product", ("Risk", "DRESS")))

    found = await facts(notices).drug_details("1")

    assert found is not None
    assert len(found["sfda_notices"]) == MAX_NOTICES
    assert found["sfda_notices"][0]["about"] == "this product"


async def test_without_the_lists_the_details_say_nothing_about_notices() -> None:
    found = await facts(None).drug_details("1")

    assert found is not None
    assert "sfda_notices" not in found
