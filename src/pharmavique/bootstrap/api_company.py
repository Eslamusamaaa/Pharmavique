"""Company views: a company's own products and rivals, the market map of an ingredient, thin
strengths and forms, and the radar.

For the `company` role (and the operator). Everything is computed from official registry rows. There
are no sales, stock or demand figures here, so a thin cell is "few registered makers", never
"unmet demand". Prices are registered prices per pack as the source states them.
"""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from pharmavique.analytics.application.service import AnalyticsService, UnknownCompany
from pharmavique.analytics.domain.company import RivalCell
from pharmavique.analytics.domain.market import (
    THIN_AT,
    Gaps,
    MarketMap,
    MarketProduct,
    PriceRange,
)
from pharmavique.analytics.domain.radar import RadarItem
from pharmavique.bootstrap.api_auth import require_roles
from pharmavique.bootstrap.api_drugs import DISCLAIMER
from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal, Role
from pharmavique.shared_kernel.text import normalize_text

router = APIRouter(prefix="/v1/company", tags=["company"])

NOTE = (
    "Counts come from the official registry (SFDA) rows as of the last rebuild. They are not "
    "sales, stock or demand figures. Prices are registered prices per pack; packs differ."
)
GAP_NOTE = (
    "A thin cell has few registered makers. A missing cell is a strength and a form that both "
    "exist for this ingredient but never together; it may not make sense clinically or legally. "
    "Neither says anything about demand."
)
RIVAL_NOTE = (
    "Rivals are listed products with the same active ingredients, the same strength and the same "
    "dosage form as the registry states them. That is not a statement that one can replace "
    "another. Prices are registered prices per pack; packs differ."
)
RIVALS_SHOWN = 20  # per strength and form; `rivals_total` always says how many there are

Caller = Annotated[Principal, Depends(require_roles(Role.COMPANY, Role.OPERATOR))]


def get_analytics(request: Request) -> AnalyticsService:
    service: AnalyticsService | None = request.app.state.analytics
    if service is None:
        raise HTTPException(
            status_code=503,
            detail="company views are not configured: set PHARMAVIQUE_DATABASE_URL, migrate, "
            "and run `pharmavique analytics-rebuild`",
        )
    return service


Analytics = Annotated[AnalyticsService, Depends(get_analytics)]


class PriceRangeOut(BaseModel):
    currency_code: str | None
    currency_basis: str  # "source_stated", "owner_assumption" or "unconfirmed"; always shown
    count: int
    lowest: Decimal
    highest: Decimal


class CountOut(BaseModel):
    name: str
    count: int


class CompanyOut(BaseModel):
    name: str
    listed: int
    withdrawn: int


class CompaniesOut(BaseModel):
    count: int
    items: list[CompanyOut]


class CompanyProductOut(BaseModel):
    register_number: str
    trade_name_en: str | None
    trade_name_ar: str | None
    ingredients: list[str]
    strength: str  # each ingredient with its strength, as the registry states it
    dosage_form: str
    marketing_company: str | None
    listing_status: str
    price: Decimal | None
    currency_code: str | None
    currency_basis: str | None


class CompanyOverviewOut(BaseModel):
    company: str
    listed: int
    withdrawn: int
    ingredient_sets: int
    without_price: int
    forms: list[CountOut]
    price_ranges: list[PriceRangeOut]
    matching: int  # products that match `q` (all of them without it)
    offset: int
    items: list[CompanyProductOut]
    note: str = NOTE
    disclaimer: str = DISCLAIMER


class RivalCellOut(BaseModel):
    ingredients: list[str]
    strength: str
    dosage_form: str
    my_products: list[CompanyProductOut]
    my_prices: list[PriceRangeOut]
    companies: int
    rivals_total: int
    rivals: list[CompanyProductOut]
    rival_prices: list[PriceRangeOut]


class RivalsOut(BaseModel):
    company: str
    count: int  # strengths and forms compared
    alone: int  # of them, those no other company sells
    not_compared: int  # own products that state no strength or form
    top_rivals: list[CountOut]
    offset: int
    items: list[RivalCellOut]
    note: str = RIVAL_NOTE
    disclaimer: str = DISCLAIMER


class GroupOut(BaseModel):
    ingredients: list[str]
    listed: int
    withdrawn: int
    makers: int
    forms: list[CountOut]
    strengths: list[CountOut]
    price_ranges: list[PriceRangeOut]


class MarketMapOut(BaseModel):
    ingredient: str
    listed: int
    withdrawn: int
    makers: int
    top_makers: list[CountOut]
    groups: list[GroupOut]
    note: str = NOTE
    disclaimer: str = DISCLAIMER


class GapCellOut(BaseModel):
    ingredients: list[str]
    strength: str
    dosage_form: str
    products: int
    makers: int
    thin: bool


class MissingCellOut(BaseModel):
    ingredients: list[str]
    strength: str
    dosage_form: str


class GapsOut(BaseModel):
    ingredient: str
    thin_at: int
    cells: list[GapCellOut]
    missing: list[MissingCellOut]
    note: str = GAP_NOTE
    disclaimer: str = DISCLAIMER


class RadarItemOut(BaseModel):
    kind: str  # added, relisted, withdrawn, price_changed
    register_number: str
    trade_name_en: str | None
    trade_name_ar: str | None
    marketing_company: str | None
    ingredients: list[str]
    occurred_at: datetime
    old_price: str | None
    new_price: str | None
    currency_code: str | None
    currency_basis: str | None


class RadarOut(BaseModel):
    ingredient: str | None
    company: str | None = None
    days: int
    count: int
    items: list[RadarItemOut]
    note: str = (
        "Changes seen in the registry since the radar started counting (the first rebuild). "
        "It shows what changed, not why."
    )
    disclaimer: str = DISCLAIMER


def _pairs(rows: tuple[tuple[str, int], ...]) -> list[CountOut]:
    return [CountOut(name=name, count=count) for name, count in rows]


def _ranges(rows: tuple[PriceRange, ...]) -> list[PriceRangeOut]:
    return [
        PriceRangeOut(
            currency_code=r.currency_code,
            currency_basis=r.currency_basis,
            count=r.count,
            lowest=r.lowest,
            highest=r.highest,
        )
        for r in rows
    ]


def _product_out(product: MarketProduct) -> CompanyProductOut:
    return CompanyProductOut(
        register_number=product.register_number,
        trade_name_en=product.trade_name_en,
        trade_name_ar=product.trade_name_ar,
        ingredients=list(product.combination),
        strength=product.strength_key,
        dosage_form=product.form_key,
        marketing_company=product.marketing_company,
        listing_status=product.listing_status,
        price=product.price_amount,
        currency_code=product.price_currency_code,
        currency_basis=product.price_currency_basis,
    )


def _cell_out(cell: RivalCell) -> RivalCellOut:
    return RivalCellOut(
        ingredients=list(cell.ingredients),
        strength=cell.strength_key,
        dosage_form=cell.dosage_form,
        my_products=[_product_out(p) for p in cell.mine],
        my_prices=_ranges(cell.my_prices),
        companies=cell.companies,
        rivals_total=len(cell.rivals),
        rivals=[_product_out(p) for p in cell.rivals[:RIVALS_SHOWN]],
        rival_prices=_ranges(cell.rival_prices),
    )


def _matches(product: MarketProduct, words: str) -> bool:
    names = (product.trade_name_en, product.trade_name_ar, *product.combination)
    return any(words in normalize_text(name) for name in names if name)


def _map_out(result: MarketMap) -> MarketMapOut:
    return MarketMapOut(
        ingredient=result.ingredient,
        listed=result.listed,
        withdrawn=result.withdrawn,
        makers=result.makers,
        top_makers=_pairs(result.top_makers),
        groups=[
            GroupOut(
                ingredients=list(g.ingredients),
                listed=g.listed,
                withdrawn=g.withdrawn,
                makers=g.makers,
                forms=_pairs(g.forms),
                strengths=_pairs(g.strengths),
                price_ranges=_ranges(g.price_ranges),
            )
            for g in result.groups
        ],
    )


def _gaps_out(result: Gaps) -> GapsOut:
    return GapsOut(
        ingredient=result.ingredient,
        thin_at=result.thin_at,
        cells=[
            GapCellOut(
                ingredients=list(c.ingredients),
                strength=c.strength_key,
                dosage_form=c.dosage_form,
                products=c.products,
                makers=c.makers,
                thin=c.thin,
            )
            for c in result.cells
        ],
        missing=[
            MissingCellOut(
                ingredients=list(m.ingredients), strength=m.strength_key, dosage_form=m.dosage_form
            )
            for m in result.missing
        ],
    )


def _radar_out(item: RadarItem) -> RadarItemOut:
    event = item.event
    return RadarItemOut(
        kind=event.kind.value,
        register_number=event.register_number,
        trade_name_en=item.trade_name_en,
        trade_name_ar=item.trade_name_ar,
        marketing_company=item.marketing_company,
        ingredients=list(item.ingredients),
        occurred_at=event.occurred_at,
        old_price=event.old_price,
        new_price=event.new_price,
        currency_code=event.currency_code,
        currency_basis=event.currency_basis,
    )


Name = Annotated[str, Query(min_length=1, max_length=200, description="a name from /companies")]
Offset = Annotated[int, Query(ge=0, le=20_000)]


@router.get("/companies", response_model=CompaniesOut, summary="Marketing companies by name")
async def companies(
    _: Caller,
    service: Analytics,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    market: Market = Market.SA,
) -> CompaniesOut:
    found = await service.companies(market, q, limit)
    items = [CompanyOut(name=c.name, listed=c.listed, withdrawn=c.withdrawn) for c in found]
    return CompaniesOut(count=len(items), items=items)


@router.get("/overview", response_model=CompanyOverviewOut, summary="One company's own products")
async def overview(
    _: Caller,
    service: Analytics,
    company: Name,
    q: Annotated[str | None, Query(max_length=100)] = None,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    market: Market = Market.SA,
) -> CompanyOverviewOut:
    try:
        result = await service.overview(market, company)
    except UnknownCompany as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    words = normalize_text(q or "")
    found = [p for p in result.products if _matches(p, words)] if words else result.products
    return CompanyOverviewOut(
        company=result.company,
        listed=result.listed,
        withdrawn=result.withdrawn,
        ingredient_sets=result.ingredient_sets,
        without_price=result.without_price,
        forms=_pairs(result.forms),
        price_ranges=_ranges(result.price_ranges),
        matching=len(found),
        offset=offset,
        items=[_product_out(p) for p in found[offset : offset + limit]],
    )


@router.get("/rivals", response_model=RivalsOut, summary="Who else sells what a company sells")
async def rivals(
    _: Caller,
    service: Analytics,
    company: Name,
    offset: Offset = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    market: Market = Market.SA,
) -> RivalsOut:
    try:
        found, view = await service.rivals(market, company)
    except UnknownCompany as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    return RivalsOut(
        company=found.name,
        count=len(view.cells),
        alone=view.alone,
        not_compared=view.not_compared,
        top_rivals=_pairs(view.top_rivals),
        offset=offset,
        items=[_cell_out(c) for c in view.cells[offset : offset + limit]],
    )


@router.get("/market", response_model=MarketMapOut, summary="Who sells an ingredient, and how")
async def market_map(
    _: Caller,
    service: Analytics,
    ingredient: Annotated[str, Query(min_length=2, max_length=120)],
    market: Market = Market.SA,
) -> MarketMapOut:
    try:
        return _map_out(await service.market_map(market, ingredient))
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("/gaps", response_model=GapsOut, summary="Thin and missing strengths and forms")
async def gaps(
    _: Caller,
    service: Analytics,
    ingredient: Annotated[str, Query(min_length=2, max_length=120)],
    thin_at: Annotated[int, Query(ge=0, le=20)] = THIN_AT,
    market: Market = Market.SA,
) -> GapsOut:
    try:
        return _gaps_out(await service.gaps(market, ingredient, thin_at))
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("/radar", response_model=RadarOut, summary="What changed in the registry lately")
async def radar(
    _: Caller,
    service: Analytics,
    ingredient: Annotated[str | None, Query(min_length=2, max_length=120)] = None,
    company: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    market: Market = Market.SA,
) -> RadarOut:
    try:
        found = await service.radar(market, ingredient, days, limit, company)
    except UnknownCompany as error:
        raise HTTPException(status_code=404, detail=str(error)) from None
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return RadarOut(
        ingredient=ingredient.upper() if ingredient else None,
        company=company,
        days=days,
        count=len(found),
        items=[_radar_out(item) for item in found],
    )
