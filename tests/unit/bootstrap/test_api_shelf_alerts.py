"""What a pharmacist is told about the medicines on their shelf list."""

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx

from pharmavique.bootstrap.api import create_app
from pharmavique.catalog.contracts.queries import (
    CardPage,
    ListItem,
    PriceChange,
    PriceDetail,
    ProductCard,
)
from pharmavique.catalog.domain.list_linking import UNSTATED, Scope
from pharmavique.foundation.clock import SystemClock
from pharmavique.identity.infrastructure.tokens import JwtAccessTokens
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal, Role
from pharmavique.watchlist.application.shelf import ShelfService
from pharmavique.watchlist.domain.model import ShelfItem

TOKENS = JwtAccessTokens("k" * 40)
NOW = datetime.now(UTC)
RECENT = (NOW - timedelta(days=10)).date().isoformat()
OLD = (NOW - timedelta(days=200)).date().isoformat()


def card(number: str, status: str = "listed") -> ProductCard:
    return ProductCard(
        market=Market.SA,
        register_number=number,
        trade_name_en=f"DRUG {number}",
        trade_name_ar=None,
        ingredient_names=("PARACETAMOL",),
        dosage_form_en="Tablet",
        dosage_form_ar=None,
        marketing_company="ACME",
        manufacturers=(),
        atc_codes=(),
        listing_status=status,
        authorization_status=None,
        marketing_status=None,
    )


def row(
    list_name: str,
    *cells: tuple[str, str],
    scope: Scope = "product",
    reason: str = "same substance and brand",
) -> ListItem:
    return ListItem(
        list_name=list_name,
        confidence="matched" if scope == "product" else "possible",
        reason=reason,
        cells=cells,
        detail=(),
        facets=(("availability", "unavailable"),) if list_name == "drug-shortage" else (),
        link="/en/node/1",
        source_ref="https://www.sfda.gov.sa/en/list?page=0",
        fetched_at=NOW,
        trust="official",
        scope=scope,
    )


def alert(title: str, published: str, scope: Scope = "product") -> ListItem:
    return row("safety-alert", ("Title", title), ("Date", published), scope=scope)


class Facts:
    def __init__(
        self, items: dict[str, tuple[ListItem, ...]], changes: dict[str, PriceChange] | None = None
    ) -> None:
        self.items = items
        self.changes = changes or {}

    async def list_items_by_product(
        self, market: Market, register_numbers: Sequence[str], list_names: Sequence[str]
    ) -> dict[str, tuple[ListItem, ...]]:
        found = {
            n: tuple(i for i in self.items.get(n, ()) if i.list_name in list_names)
            for n in register_numbers
        }
        return {n: items for n, items in found.items() if items}

    async def price_changes(
        self, market: Market, register_numbers: Sequence[str], since: datetime
    ) -> dict[str, PriceChange]:
        return {n: c for n, c in self.changes.items() if n in register_numbers}


class ShelfStore:
    def __init__(self, numbers: Sequence[str]) -> None:
        self.numbers = numbers

    async def add_shelf_items(
        self, user_id: UUID, register_numbers: Iterable[str], at: datetime
    ) -> int:
        raise NotImplementedError

    async def remove_shelf_item(self, user_id: UUID, register_number: str) -> bool:
        raise NotImplementedError

    async def shelf(self, user_id: UUID) -> list[ShelfItem]:
        return [ShelfItem(n, NOW) for n in self.numbers]


class Catalog:
    def __init__(self, cards: Sequence[ProductCard]) -> None:
        self.cards = cards

    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(c for c in self.cards if c.register_number in register_numbers)

    async def export_cards(self, market: Market, after: str | None, limit: int) -> CardPage:
        raise NotImplementedError


async def alerts(
    facts: Facts | None, *cards: ProductCard, role: Role = Role.PHARMACIST
) -> httpx.Response:
    app = create_app(
        catalog=Catalog(cards),
        shelf=ShelfService(ShelfStore([c.register_number for c in cards]), SystemClock()),
        shelf_facts=facts,
        token_verifier=TOKENS,
    )
    token, _ = TOKENS.issue(Principal(uuid4(), None, frozenset({role})), NOW)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.get("/v1/me/shelf/alerts", headers={"Authorization": f"Bearer {token}"})


def only(response: httpx.Response) -> dict[str, Any]:
    (item,) = response.json()["items"]
    found: dict[str, Any] = item
    return found


async def test_only_medicines_with_something_to_tell_are_listed() -> None:
    facts = Facts({"1": (row("drug-shortage", ("Availability Status", "Unavailable")),)})
    response = await alerts(facts, card("1"), card("2"))
    body = response.json()
    assert (body["shelf_count"], body["count"]) == (2, 1)
    assert only(response)["shortage"] == "listed_in_shortage"
    assert "no such record" in body["note"]


async def test_a_shortage_row_that_states_no_strength_is_only_possible() -> None:
    unstated = row(
        "drug-shortage", ("Availability Status", "x"), scope="uncertain", reason=UNSTATED
    )
    other_brand = row("drug-shortage", ("Availability Status", "x"), scope="substance")
    assert only(await alerts(Facts({"1": (unstated,)}), card("1")))["shortage"] == "possibly_listed"
    assert (await alerts(Facts({"1": (other_brand,)}), card("1"))).json()["items"] == []


async def test_notices_are_recent_dated_and_surely_about_the_medicine() -> None:
    facts = Facts(
        {
            "1": (
                alert("New one", RECENT),
                alert("New one", RECENT),  # the same alert linked twice
                alert("Old one", OLD),
                alert("No date", "soon"),
                alert("Another brand", RECENT, scope="uncertain"),
                alert("Its substance", RECENT, scope="substance"),
                # a circular about the substance is about someone else's batch
                row("drugs-circulars", ("Date", RECENT), scope="substance"),
            )
        }
    )
    notices = only(await alerts(facts, card("1")))["notices"]
    assert [(n["title"], n["about"]) for n in notices] == [
        ("New one", "product"),
        ("Its substance", "substance"),
    ]
    assert notices[0]["published"] == RECENT
    assert notices[0]["source_url"] == "https://www.sfda.gov.sa/en/node/1"


async def test_a_price_change_keeps_its_currency_and_what_the_currency_rests_on() -> None:
    change = PriceChange(
        old=PriceDetail(Decimal("10"), "SAR", "owner_assumption"),
        new=PriceDetail(Decimal("12.5"), "SAR", "owner_assumption"),
        changed_at=NOW,
    )
    price = only(await alerts(Facts({}, {"1": change}), card("1")))["price_change"]
    assert (price["old"], price["new"]) == ("10", "12.5")
    assert (price["currency_code"], price["currency_basis"]) == ("SAR", "owner_assumption")


async def test_shortages_come_first_then_withdrawn_then_notices() -> None:
    facts = Facts(
        {
            "1": (alert("New one", RECENT),),
            "3": (row("drug-shortage", ("Availability Status", "Unavailable")),),
        }
    )
    body = (await alerts(facts, card("1"), card("2", "withdrawn"), card("3"))).json()
    assert [i["register_number"] for i in body["items"]] == ["3", "2", "1"]
    assert body["items"][1]["withdrawn"] is True


async def test_an_empty_shelf_has_no_alerts_and_other_roles_are_refused() -> None:
    assert (await alerts(Facts({}))).json()["shelf_count"] == 0
    assert (await alerts(Facts({}), role=Role.PATIENT)).status_code == 403
    assert (await alerts(None, card("1"))).status_code == 503
