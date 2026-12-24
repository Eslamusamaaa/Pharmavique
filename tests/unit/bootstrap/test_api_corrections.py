"""/v1/recognition/corrections with fakes: signed-in people, their agreement, one word kept."""

from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

import httpx

from pharmavique.bootstrap.api import create_app
from pharmavique.bootstrap.features import Features, get_features
from pharmavique.catalog.contracts.queries import CardPage, ProductCard
from pharmavique.foundation.clock import SystemClock
from pharmavique.identity.infrastructure.tokens import JwtAccessTokens
from pharmavique.recognition.application.corrections import CorrectionService
from pharmavique.recognition.domain.corrections import Correction
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal, Role

TOKENS = JwtAccessTokens("k" * 40)
PATH = "/v1/recognition/corrections"


class Store:
    def __init__(self) -> None:
        self.answers: dict[UUID, bool] = {}
        self.kept: list[Correction] = []

    async def agreed(self, user_id: UUID) -> bool | None:
        return self.answers.get(user_id)

    async def answer(self, user_id: UUID, agreed: bool, at: datetime) -> None:
        self.answers[user_id] = agreed

    async def keep(self, user_id: UUID, found: Correction, at: datetime) -> bool:
        if self.answers.get(user_id):
            self.kept.append(found)
            return True
        return False

    async def mine(self, user_id: UUID, words: Collection[str]) -> Mapping[str, str]:
        return {}

    async def people(self, words: Collection[str]) -> Mapping[str, Mapping[str, int]]:
        return {}

    async def forget(self, user_id: UUID) -> None:
        self.answers.pop(user_id, None)


class Catalog:
    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        if "1" not in register_numbers:
            return ()
        return (
            ProductCard(
                market=Market.SA,
                register_number="1",
                trade_name_en="GLUCOPHAGE 500 MG TAB",
                trade_name_ar=None,
                ingredient_names=("METFORMIN",),
                dosage_form_en="Tablet",
                dosage_form_ar=None,
                marketing_company=None,
                manufacturers=(),
                atc_codes=(),
                listing_status="listed",
                authorization_status=None,
                marketing_status=None,
            ),
        )

    async def export_cards(self, market: Market, after: str | None, limit: int) -> CardPage:
        raise NotImplementedError


def client(store: Store, features: Features | None = None) -> httpx.AsyncClient:
    app = create_app(
        catalog=Catalog(),
        corrections=CorrectionService(store, SystemClock()),
        token_verifier=TOKENS,
    )
    if features:
        app.dependency_overrides[get_features] = lambda: features
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def headers(user: UUID) -> dict[str, str]:
    token, _ = TOKENS.issue(Principal(user, None, frozenset({Role.PATIENT})), datetime.now(UTC))
    return {"Authorization": f"Bearer {token}"}


async def test_a_correction_is_kept_only_after_the_person_agrees() -> None:
    store, me = Store(), headers(uuid4())
    body = {"name_read": "Glucofage", "register_number": "1"}
    async with client(store) as c:
        assert (await c.get(f"{PATH}/consent", headers=me)).json() == {"agreed": None}
        assert (await c.post(PATH, json=body, headers=me)).json() == {"kept": False}

        assert (
            await c.put(f"{PATH}/consent", json={"agreed": True}, headers=me)
        ).status_code == 204
        assert (await c.get(f"{PATH}/consent", headers=me)).json() == {"agreed": True}
        assert (await c.post(PATH, json=body, headers=me)).json() == {"kept": True}
        name = {"name_read": "Ahmed Hassan", "register_number": "1"}
        assert (await c.post(PATH, json=name, headers=me)).json() == {"kept": False}
        unknown = {"name_read": "Glucofage", "register_number": "9"}
        assert (await c.post(PATH, json=unknown, headers=me)).status_code == 404

    assert store.kept == [Correction("glucofage", "glucophage")]


async def test_it_needs_an_account_and_the_feature() -> None:
    async with client(Store()) as c:
        assert (await c.get(f"{PATH}/consent")).status_code == 401
    async with client(Store(), Features(corrections=False)) as c:
        assert (await c.get(f"{PATH}/consent", headers=headers(uuid4()))).status_code == 404
