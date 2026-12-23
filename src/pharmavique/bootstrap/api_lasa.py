"""Look-alike sound-alike (LASA) names for a drug, shown on the drug page.

It tells the reader that a differently named drug is spelled or sounds alike, so a label or a
handwritten line deserves a second look. It says nothing about the drugs themselves, whether they
treat the same thing, or which one to use. The weekly refresh stores every product's look-alikes
(`similar-names-rebuild`); a product it has not seen yet (or a database without the table) falls
back to the name index, built from the catalog on first use.
"""

import asyncio
import logging
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from pharmavique.bootstrap.api_drugs import DISCLAIMER, get_catalog
from pharmavique.bootstrap.cached_response import cached_json
from pharmavique.catalog.contracts.queries import (
    CatalogNames,
    CatalogQueries,
    ProductCard,
    TradeName,
)
from pharmavique.search.application.ports import (
    ProductNames,
    SimilarNameStore,
    StoredSimilarNames,
)
from pharmavique.search.application.similar_names import WINDOW, build_indexes
from pharmavique.search.domain.lasa import LasaIndex, LasaMatch
from pharmavique.shared_kernel.market import Market

router = APIRouter(prefix="/v1", tags=["lasa"])

_log = logging.getLogger(__name__)

PAGE = 5000
MAX_AGE_SECONDS = 24 * 3600
NOTE = (
    "These names are spelled or sound like this one. Double-check the name on a label or a "
    "prescription. The list is computed from names only and has not been reviewed by a pharmacist."
)


class LasaState:
    """The English and Arabic name indexes of one market, rebuilt once a day."""

    def __init__(self, english: LasaIndex, arabic: LasaIndex) -> None:
        self.english = english
        self.arabic = arabic
        self.built_at = time.monotonic()

    def fresh(self) -> bool:
        return time.monotonic() - self.built_at < MAX_AGE_SECONDS


async def _all_names(
    catalog: CatalogQueries, names: CatalogNames | None, market: Market
) -> list[TradeName]:
    if names is not None:
        # only the names: reading every product in full took most of 3.1 s on Vercel (2026-11-25)
        return list(await names.trade_names(market))
    found: list[TradeName] = []
    after: str | None = None
    while True:
        page = await catalog.export_cards(market, after, PAGE)
        found.extend(
            TradeName(c.register_number, c.trade_name_en, c.trade_name_ar) for c in page.cards
        )
        if page.next_after is None:
            return found
        after = page.next_after


async def build_state(
    catalog: CatalogQueries, market: Market, names: CatalogNames | None = None
) -> LasaState:
    found = await _all_names(catalog, names, market)
    english, arabic = build_indexes(ProductNames(n.register_number, n.en, n.ar) for n in found)
    return LasaState(english, arabic)


class SimilarNameOut(BaseModel):
    register_number: str
    trade_name_en: str | None
    trade_name_ar: str | None
    level: str  # "high" or "medium"
    reasons: list[str]  # "sounds_alike", "spelled_alike"
    scripts: list[str]  # "en" and/or "ar": which spelling matched
    same_ingredients: bool
    ingredients: list[str]


class SimilarNamesOut(BaseModel):
    register_number: str
    count: int
    results: list[SimilarNameOut]
    reviewed: bool = False
    shown_level: str = "high"  # "high", or "all" when the weaker matches were asked for
    hidden_weaker: int = 0  # weaker matches (only spelled alike) that are not shown
    note: str = NOTE
    disclaimer: str = DISCLAIMER


_lock = asyncio.Lock()


async def _state(request: Request, catalog: CatalogQueries, market: Market) -> LasaState:
    state: LasaState | None = request.app.state.lasa
    if state is not None and state.fresh():
        return state
    async with _lock:
        state = request.app.state.lasa
        if state is None or not state.fresh():
            names: CatalogNames | None = getattr(request.app.state, "catalog_names", None)
            state = await build_state(catalog, market, names)
            request.app.state.lasa = state
        return state


async def _look_alikes(
    request: Request, catalog: CatalogQueries, market: Market, register_number: str
) -> list[tuple[str, LasaMatch]]:
    store: SimilarNameStore | None = getattr(request.app.state, "similar_names", None)
    if store is not None:
        try:
            stored = await store.find(market, register_number)
        except Exception:  # no table yet, or the database hiccuped: the index still answers
            _log.warning("stored similar names unavailable; building the index", exc_info=True)
            stored = None
        if stored is not None:
            return [("en", m) for m in stored.english] + [("ar", m) for m in stored.arabic]
    state = await _state(request, catalog, market)
    return [("en", m) for m in state.english.similar_to(register_number, WINDOW)] + [
        ("ar", m) for m in state.arabic.similar_to(register_number, WINDOW)
    ]


def _merge(
    found: list[tuple[str, LasaMatch]],
) -> dict[str, tuple[LasaMatch, list[str], set[str]]]:
    merged: dict[str, tuple[LasaMatch, list[str], set[str]]] = {}
    for script, match in found:
        if match.register_number not in merged:
            merged[match.register_number] = (match, [script], set(match.reasons))
            continue
        best, scripts, reasons = merged[match.register_number]
        reasons |= set(match.reasons)
        scripts.append(script)
        merged[match.register_number] = (
            match if match.score > best.score else best,
            scripts,
            reasons,
        )
    return merged


def _out(
    card: ProductCard, base: ProductCard, match: LasaMatch, scripts: list[str], reasons: set[str]
) -> SimilarNameOut:
    return SimilarNameOut(
        register_number=card.register_number,
        trade_name_en=card.trade_name_en,
        trade_name_ar=card.trade_name_ar,
        level=match.level,
        reasons=sorted(reasons),
        scripts=sorted(scripts),
        same_ingredients=set(card.ingredient_names) == set(base.ingredient_names),
        ingredients=list(card.ingredient_names),
    )


@router.get(
    "/products/{register_number}/similar-names",
    response_model=SimilarNamesOut,
    summary="Drugs whose names are spelled or sound like this one (informational)",
)
async def similar_names(
    request: Request,
    register_number: str,
    catalog: Annotated[CatalogQueries, Depends(get_catalog)],
    market: Market = Market.SA,
    limit: Annotated[int, Query(ge=1, le=30)] = 10,
    include_weaker: Annotated[
        bool, Query(description="also list matches that are only spelled alike")
    ] = False,
) -> Response:
    async def compute() -> SimilarNamesOut:
        cards = await catalog.get_cards(market, [register_number])
        if not cards:
            raise HTTPException(status_code=404, detail="no such drug in the catalog")
        base = cards[0]
        merged = _merge(await _look_alikes(request, catalog, market, register_number))
        ranked_all = sorted(merged.items(), key=lambda kv: (-kv[1][0].score, kv[0]))
        # On the real catalog about a quarter of the names had some match, which is too many to be
        # useful: only the strong ones (they sound alike, or are very close in spelling) show by
        # default.
        strong = [kv for kv in ranked_all if kv[1][0].level == "high"]
        ranked = (ranked_all if include_weaker else strong)[:limit]
        hidden = 0 if include_weaker else len(ranked_all) - len(strong)
        others = {
            c.register_number: c for c in await catalog.get_cards(market, [n for n, _ in ranked])
        }
        results = [
            _out(others[number], base, match, scripts, reasons)
            for number, (match, scripts, reasons) in ranked
            if number in others
        ]
        return SimilarNamesOut(
            register_number=register_number,
            count=len(results),
            results=results,
            shown_level="all" if include_weaker else "high",
            hidden_weaker=hidden,
        )

    return await cached_json(
        request,
        "similar-names",
        [register_number, market.value, str(limit), str(include_weaker)],
        compute,
    )


class LookAlikeOut(BaseModel):
    register_number: str
    trade_name_en: str | None
    trade_name_ar: str | None
    ingredients: list[str]


class NameWarningOut(BaseModel):
    register_number: str
    look_alikes: list[LookAlikeOut]


class NameWarningsOut(BaseModel):
    items: list[NameWarningOut]  # only products that have a look-alike
    not_checked: list[str]  # products whose names were not compared yet
    note: str = NOTE
    disclaimer: str = DISCLAIMER


MAX_PRODUCTS = 30  # one page of search results
MAX_LOOK_ALIKES = 2


def _strong(stored: StoredSimilarNames) -> list[LasaMatch]:
    """The strong matches, best first, one per brand (a brand has a row for each pack)."""
    ranked = sorted(
        (m for m in (*stored.english, *stored.arabic) if m.level == "high"),
        key=lambda m: (-m.score, m.register_number),
    )
    brands: dict[str, LasaMatch] = {}
    for match in ranked:
        brands.setdefault(match.brand, match)
    return list(brands.values())


@router.get(
    "/similar-names",
    response_model=NameWarningsOut,
    summary="Names easily mixed up with these drugs' names, for a page of search results",
)
async def name_warnings(
    request: Request,
    catalog: Annotated[CatalogQueries, Depends(get_catalog)],
    register_numbers: Annotated[list[str], Query(min_length=1, max_length=MAX_PRODUCTS)],
    market: Market = Market.SA,
) -> Response:
    """Only look-alikes with other active ingredients: mixing those up gives another medicine."""
    numbers = sorted(set(register_numbers))

    async def compute() -> NameWarningsOut:
        store: SimilarNameStore | None = getattr(request.app.state, "similar_names", None)
        stored = await store.find_many(market, numbers) if store is not None else {}
        strong = {number: _strong(row) for number, row in stored.items()}
        wanted = {*stored, *(m.register_number for found in strong.values() for m in found)}
        cards = {c.register_number: c for c in await catalog.get_cards(market, sorted(wanted))}
        items = []
        for number, found in sorted(strong.items()):
            base = cards.get(number)
            if base is None:
                continue
            others = [cards[m.register_number] for m in found if m.register_number in cards]
            different = [
                o
                for o in others
                if o.listing_status == "listed"
                and set(o.ingredient_names) != set(base.ingredient_names)
            ]
            if different:
                items.append(
                    NameWarningOut(
                        register_number=number,
                        look_alikes=[
                            LookAlikeOut(
                                register_number=o.register_number,
                                trade_name_en=o.trade_name_en,
                                trade_name_ar=o.trade_name_ar,
                                ingredients=list(o.ingredient_names),
                            )
                            for o in different[:MAX_LOOK_ALIKES]
                        ],
                    )
                )
        return NameWarningsOut(items=items, not_checked=[n for n in numbers if n not in stored])

    return await cached_json(request, "name-warnings", [",".join(numbers), market.value], compute)
