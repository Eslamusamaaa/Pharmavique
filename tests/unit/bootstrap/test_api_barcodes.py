"""/v1/recognition/barcodes with fakes: signed-in people only, nothing named without agreement."""

from collections import Counter
from collections.abc import AsyncIterator, Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx
import pytest

from pharmavique.bootstrap.api import create_app
from pharmavique.bootstrap.features import Features, get_features
from pharmavique.catalog.contracts.queries import CardPage, ProductCard
from pharmavique.foundation.clock import SystemClock
from pharmavique.identity.infrastructure.tokens import JwtAccessTokens
from pharmavique.recognition.application.barcodes import BarcodeService
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal, Role

TOKENS = JwtAccessTokens("k" * 40)
PATH = "/v1/recognition/barcodes"
GTIN = "06281234567895"  # made for these tests; only its check digit matters


class Store:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, UUID], str] = {}

    async def counts(self, gtin: str) -> Mapping[str, int]:
        return Counter(register for (number, _), register in self.rows.items() if number == gtin)

    async def confirm(self, user_id: UUID, gtin: str, register_number: str, at: datetime) -> None:
        self.rows[(gtin, user_id)] = register_number

    async def forget(self, user_id: UUID) -> None:
        self.rows = {k: v for k, v in self.rows.items() if k[1] != user_id}


class Catalog:
    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(
            ProductCard(
                market=Market.SA, register_number=n, trade_name_en="PANADOL EXTRA",
                trade_name_ar=None, ingredient_names=("X",), dosage_form_en="Tablet",
                dosage_form_ar=None, marketing_company=None, manufacturers=(), atc_codes=(),
                listing_status="listed", authorization_status=None, marketing_status=None,
            )
            for n in register_numbers
            if n in ("1-1", "2-2")
        )  # fmt: skip

    async def export_cards(self, market: Market, after: str | None, limit: int) -> CardPage:
        raise NotImplementedError


def signed_in(user: UUID | None = None) -> dict[str, str]:
    who = Principal(user or uuid4(), None, frozenset({Role.PATIENT}))
    token, _ = TOKENS.issue(who, datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def api() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(
        catalog=Catalog(),
        barcodes=BarcodeService(Store(), SystemClock()),
        token_verifier=TOKENS,
        rate_limit_per_minute=0,
        heavy_rate_limit_per_minute=0,
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_guests_neither_look_up_nor_confirm(api: httpx.AsyncClient) -> None:
    body = {"gtin": GTIN, "register_number": "1-1"}

    assert (await api.get(f"{PATH}/{GTIN}")).status_code == 401
    assert (await api.post(PATH, json=body)).status_code == 401


async def test_the_product_is_possible_then_confirmed(api: httpx.AsyncClient) -> None:
    unknown = (await api.get(f"{PATH}/{GTIN}", headers=signed_in())).json()
    body = {"gtin": GTIN, "register_number": "1-1"}
    first = (await api.post(PATH, json=body, headers=signed_in())).json()
    await api.post(PATH, json=body, headers=signed_in())
    after = (await api.get(f"{PATH}/{GTIN}", headers=signed_in())).json()

    assert (unknown["status"], unknown["product"]) == ("unknown", None)
    assert (first["status"], first["product"]["register_number"]) == ("possible", "1-1")
    assert after["status"] == "confirmed"
    assert after["trust"] == "unofficial_unverified"  # people said so, not SFDA


async def test_a_misread_code_and_an_unknown_product_are_refused(api: httpx.AsyncClient) -> None:
    me = signed_in()
    wrong = {"gtin": GTIN[:-1] + "4", "register_number": "1-1"}
    stranger = {"gtin": GTIN, "register_number": "9-9"}

    assert (await api.get(f"{PATH}/{GTIN[:-1]}4", headers=me)).status_code == 422
    assert (await api.post(PATH, json=wrong, headers=me)).status_code == 422
    assert (await api.post(PATH, json=stranger, headers=me)).status_code == 404


async def test_the_feature_can_be_switched_off(api: httpx.AsyncClient) -> None:
    app = api._transport.app  # type: ignore[attr-defined]
    app.dependency_overrides[get_features] = lambda: Features(barcode=False)

    assert (await api.get(f"{PATH}/{GTIN}", headers=signed_in())).status_code == 404
