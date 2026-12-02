"""`GET /v1/search/smart`: the quick name search first; only when it is weak, the smart search
(a model with the web and the registry). Needs an account: it runs a model."""

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest

from pharmavique.bootstrap.api import create_app, use_shared_store
from pharmavique.bootstrap.rate_limit import HEAVY_PREFIXES
from pharmavique.catalog.contracts.queries import CardPage, ProductCard
from pharmavique.foundation.kv import MemoryStore
from pharmavique.identity.infrastructure.tokens import JwtAccessTokens
from pharmavique.search.application.handlers import SearchProductsHandler
from pharmavique.search.domain.documents import ProductKey, ProductToIndex, build_document
from pharmavique.search.domain.smart import SmartHit, SmartResult, WebSource
from pharmavique.search.infrastructure.memory import InMemorySearchIndex
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal, Role


def card(number: str, name_en: str, ingredient: str) -> ProductCard:
    return ProductCard(
        market=Market.SA,
        register_number=number,
        trade_name_en=name_en,
        trade_name_ar=None,
        ingredient_names=(ingredient,),
        dosage_form_en="Tablet",
        dosage_form_ar=None,
        marketing_company="ACME",
        manufacturers=(),
        atc_codes=(),
        listing_status="listed",
        authorization_status=None,
        marketing_status=None,
    )


CARDS = [
    card("1-100", "PANADOL EXTRA TAB", "PARACETAMOL"),
    card("1-200", "BRUFEN 400 MG TAB", "IBUPROFEN"),
]


class FakeCatalog:
    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(c for c in CARDS if c.register_number in register_numbers)

    async def export_cards(self, market: Market, after: str | None, limit: int) -> CardPage:
        raise NotImplementedError


TOKENS = JwtAccessTokens("k" * 40)
SOURCE = WebSource(1, "Pain relief", "https://www.nhs.uk/medicines/ibuprofen", "Ibuprofen ...")


class FakeSmart:
    def __init__(self, result: SmartResult) -> None:
        self.result = result
        self.asked: list[tuple[str, int]] = []

    async def resolve(self, query: str, limit: int) -> SmartResult:
        self.asked.append((query, limit))
        return self.result


def signed_in() -> dict[str, str]:
    token, _ = TOKENS.issue(Principal(uuid4(), None, frozenset({Role.PATIENT})), datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


async def _client(
    smart: FakeSmart | None, *, shared: bool = False
) -> AsyncIterator[httpx.AsyncClient]:
    """`shared`: with the read cache every API instance shares (production)."""
    index = InMemorySearchIndex()
    await index.upsert(
        [
            build_document(
                ProductToIndex(
                    key=ProductKey(c.market, c.register_number),
                    trade_name_en=c.trade_name_en,
                    trade_name_ar=c.trade_name_ar,
                    ingredient_names=c.ingredient_names,
                    marketing_company=c.marketing_company,
                    withdrawn=c.listing_status == "withdrawn",
                )
            )
            for c in CARDS
        ]
    )
    app = create_app(
        search=SearchProductsHandler(index),
        catalog=FakeCatalog(),
        token_verifier=TOKENS,
        smart_search=smart,
        rate_limit_per_minute=0,
        heavy_rate_limit_per_minute=0,
    )
    if shared:
        use_shared_store(app, MemoryStore(), 600)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
def smart() -> FakeSmart:
    return FakeSmart(SmartResult((SmartHit("1-200", "web", "IBUPROFEN", 1),), (SOURCE,), ()))


@pytest.fixture
async def client(smart: FakeSmart) -> AsyncIterator[httpx.AsyncClient]:
    async for c in _client(smart):
        yield c


async def test_a_name_the_quick_search_finds_never_calls_the_model(
    client: httpx.AsyncClient, smart: FakeSmart
) -> None:
    response = await client.get("/v1/search/smart", params={"q": "1-100"}, headers=signed_in())

    body = response.json()
    assert response.status_code == 200
    assert body["mode"] == "quick"
    assert body["results"][0]["register_number"] == "1-100"
    assert body["results"][0]["why"] == "name"
    assert smart.asked == []


async def test_a_need_the_names_do_not_match_goes_to_the_smart_search(
    client: httpx.AsyncClient, smart: FakeSmart
) -> None:
    response = await client.get(
        "/v1/search/smart", params={"q": "دواء للصداع", "limit": 5}, headers=signed_in()
    )

    body = response.json()
    assert response.status_code == 200
    assert smart.asked == [("دواء للصداع", 5)]
    assert body["mode"] == "smart"
    hit = body["results"][0]
    assert hit["register_number"] == "1-200"
    assert hit["trade_name_en"] == "BRUFEN 400 MG TAB"
    assert (hit["why"], hit["ingredient"], hit["source"]) == ("web", "IBUPROFEN", 1)
    assert body["sources"] == [{"number": 1, "title": "Pain relief", "url": SOURCE.url}]
    assert "الصيدلي" in body["note"]  # web results say the pharmacist or doctor decides
    assert "not medical advice" in body["disclaimer"].lower()
    assert "private" in response.headers["Cache-Control"]


async def test_when_the_smart_search_finds_nothing_the_quick_results_stay() -> None:
    nothing = FakeSmart(SmartResult((), (), ("Zorvex",)))
    async for client in _client(nothing):
        body = (
            await client.get("/v1/search/smart", params={"q": "zorvex"}, headers=signed_in())
        ).json()

    assert body["mode"] == "quick"
    assert body["not_in_registry"] == ["Zorvex"]
    assert body["sources"] == []
    assert body["note"] is None


@pytest.mark.parametrize(("failed", "asked"), [(True, 2), (False, 1)])
async def test_a_smart_search_whose_model_failed_is_not_kept_in_the_shared_cache(
    failed: bool, asked: int
) -> None:
    # QA 2026-12-02: a lookup made while the models were busy was served to everyone for minutes
    smart = FakeSmart(SmartResult((), (), (), failed=failed))
    async for client in _client(smart, shared=True):
        for _ in range(2):
            response = await client.get(
                "/v1/search/smart", params={"q": "مسكن لألم الأسنان"}, headers=signed_in()
            )
            assert response.status_code == 200

    assert len(smart.asked) == asked
    # the app says the smart search is busy rather than showing look-alikes as an answer
    assert response.json()["busy"] is failed


async def test_a_guest_is_asked_to_sign_in(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/search/smart", params={"q": "دواء للصداع"})

    assert response.status_code == 401


async def test_without_a_model_the_route_says_it_is_unavailable() -> None:
    async for client in _client(None):
        response = await client.get(
            "/v1/search/smart", params={"q": "دواء للصداع"}, headers=signed_in()
        )

    assert response.status_code == 503


def test_the_smart_search_counts_as_a_heavy_request() -> None:
    assert "/v1/search/smart".startswith(HEAVY_PREFIXES)
    assert not "/v1/search".startswith(HEAVY_PREFIXES)
