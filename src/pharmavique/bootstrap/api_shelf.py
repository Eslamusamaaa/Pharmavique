"""A pharmacist's shelf list (which optional features are on: `bootstrap.features`).

The shelf scan only proposes boxes; a medicine joins the list when the pharmacist confirms it. The
list says which medicines they shelve: no counts, nothing about stock. For pharmacist accounts only.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated
from urllib.parse import urljoin

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from pharmavique.bootstrap.api_auth import require_roles
from pharmavique.bootstrap.api_drugs import DISCLAIMER, ProductOut, _product, get_catalog
from pharmavique.bootstrap.api_shortage import CURRENT, shortage_status
from pharmavique.catalog.application.list_loading import NOTICE_TITLES, notice_about
from pharmavique.catalog.contracts.queries import (
    CatalogQueries,
    CatalogShelfFacts,
    ListItem,
    PriceChange,
    ProductCard,
)
from pharmavique.catalog.domain.list_dates import published_on
from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal, Role
from pharmavique.watchlist.application.shelf import ShelfService

router = APIRouter(tags=["shelf"])

MAX_CONFIRM = 100
Pharmacist = Annotated[Principal, Depends(require_roles(Role.PHARMACIST, Role.OPERATOR))]


def get_shelf(request: Request) -> ShelfService:
    service: ShelfService | None = request.app.state.shelf
    if service is None:
        raise HTTPException(status_code=503, detail="the shelf list is not configured")
    return service


def get_shelf_facts(request: Request) -> CatalogShelfFacts:
    facts: CatalogShelfFacts | None = request.app.state.shelf_facts
    if facts is None:
        raise HTTPException(status_code=503, detail="the shelf alerts are not configured")
    return facts


Shelf = Annotated[ShelfService, Depends(get_shelf)]

SAFETY_LISTS = ("safety-alert", "dhpc", "drugs-circulars", "safety-labeling")
SHORT = ("listed_in_shortage", "possibly_listed")


class ConfirmIn(BaseModel):
    register_numbers: list[str] = Field(min_length=1, max_length=MAX_CONFIRM)


class ConfirmOut(BaseModel):
    added: int
    already_on_the_shelf: int
    unknown: list[str]  # register numbers the catalog does not have: not added


class ShelfItemOut(BaseModel):
    register_number: str
    added_at: str
    product: ProductOut | None


class ShelfOut(BaseModel):
    count: int
    items: list[ShelfItemOut]
    note: str = (
        "The medicines you confirmed after scanning your shelf. It holds no counts and says "
        "nothing about stock."
    )
    disclaimer: str = DISCLAIMER


class ShelfNoticeOut(BaseModel):
    list_name: str
    about: str  # "product", or "substance" when SFDA names the active ingredient
    title: str | None  # as SFDA writes it
    published: date
    source_url: str


class ShelfPriceChangeOut(BaseModel):
    old: Decimal
    new: Decimal
    currency_code: str | None
    currency_basis: str
    changed_at: datetime


class ShelfAlertOut(BaseModel):
    register_number: str
    product: ProductOut
    withdrawn: bool
    # "listed_in_shortage", "possibly_listed" (SFDA names the brand with no strength), or none
    shortage: str | None
    notices: list[ShelfNoticeOut]
    price_change: ShelfPriceChangeOut | None


class ShelfAlertsOut(BaseModel):
    shelf_count: int
    count: int
    days: int
    items: list[ShelfAlertOut]
    note: str = (
        "What SFDA lists or published about the medicines on your shelf list, and changes of "
        "their registered price. A medicine that is not here has no such record in our data; "
        "that is not a statement about its stock or safety."
    )
    disclaimer: str = DISCLAIMER


def _notices(items: tuple[ListItem, ...], since: date) -> list[ShelfNoticeOut]:
    """Notices SFDA dated since then, linked surely enough to tell people, newest first."""
    found: list[ShelfNoticeOut] = []
    for item in items:
        about = notice_about(item.list_name, item.scope) if item.list_name != CURRENT else None
        cells = dict(item.cells)
        published = published_on(cells)
        if about is None or published is None or published < since:
            continue
        notice = ShelfNoticeOut(
            list_name=item.list_name,
            about=about,
            title=cells.get(NOTICE_TITLES.get(item.list_name) or "") or None,
            published=published,
            source_url=urljoin(item.source_ref, item.link or ""),
        )
        if notice not in found:
            found.append(notice)
    return sorted(found, key=lambda n: n.published, reverse=True)


def _alert(
    card: ProductCard, items: tuple[ListItem, ...], change: PriceChange | None, since: date
) -> ShelfAlertOut | None:
    status = shortage_status(i for i in items if i.list_name == CURRENT)
    alert = ShelfAlertOut(
        register_number=card.register_number,
        product=_product(card),
        withdrawn=card.listing_status == "withdrawn",
        shortage=status if status in SHORT else None,
        notices=_notices(items, since),
        price_change=ShelfPriceChangeOut(
            old=change.old.amount,
            new=change.new.amount,
            currency_code=change.new.currency_code,
            currency_basis=change.new.currency_basis,
            changed_at=change.changed_at,
        )
        if change
        else None,
    )
    told = alert.withdrawn or alert.shortage or alert.notices or alert.price_change
    return alert if told else None


def _urgency(alert: ShelfAlertOut) -> tuple[bool, bool, bool, bool, str]:
    return (
        alert.shortage != "listed_in_shortage",
        not alert.withdrawn,
        not alert.notices,
        alert.shortage is None,
        alert.register_number,
    )


@router.get(
    "/v1/me/shelf/alerts",
    response_model=ShelfAlertsOut,
    summary="Shortages, SFDA notices and price changes on my shelf (pharmacists)",
)
async def my_shelf_alerts(
    me: Pharmacist,
    shelf: Shelf,
    catalog: Annotated[CatalogQueries, Depends(get_catalog)],
    facts: Annotated[CatalogShelfFacts, Depends(get_shelf_facts)],
    days: Annotated[int, Query(ge=1, le=365)] = 90,
) -> ShelfAlertsOut:
    numbers = [i.register_number for i in await shelf.items(me.user_id)]
    since = datetime.now(UTC) - timedelta(days=days)
    cards = await catalog.get_cards(Market.SA, numbers) if numbers else ()
    listed = await facts.list_items_by_product(Market.SA, numbers, (CURRENT, *SAFETY_LISTS))
    changes = await facts.price_changes(Market.SA, numbers, since)
    alerts = [
        _alert(
            card,
            listed.get(card.register_number, ()),
            changes.get(card.register_number),
            since.date(),
        )
        for card in cards
    ]
    items = sorted((a for a in alerts if a is not None), key=_urgency)
    return ShelfAlertsOut(shelf_count=len(numbers), count=len(items), days=days, items=items)


@router.get("/v1/me/shelf", response_model=ShelfOut, summary="My shelf list (pharmacists)")
async def my_shelf(
    me: Pharmacist, shelf: Shelf, catalog: Annotated[CatalogQueries, Depends(get_catalog)]
) -> ShelfOut:
    items = await shelf.items(me.user_id)
    cards = {
        c.register_number: c
        for c in await catalog.get_cards(Market.SA, [i.register_number for i in items])
    }
    return ShelfOut(
        count=len(items),
        items=[
            ShelfItemOut(
                register_number=i.register_number,
                added_at=i.added_at.isoformat(),
                product=_product(cards[i.register_number]) if i.register_number in cards else None,
            )
            for i in items
        ],
    )


@router.post(
    "/v1/me/shelf", response_model=ConfirmOut, summary="Confirm medicines found on my shelf"
)
async def confirm_shelf(
    body: ConfirmIn,
    me: Pharmacist,
    shelf: Shelf,
    catalog: Annotated[CatalogQueries, Depends(get_catalog)],
) -> ConfirmOut:
    wanted = list(dict.fromkeys(r.strip() for r in body.register_numbers if r.strip()))
    known = {c.register_number for c in await catalog.get_cards(Market.SA, wanted)}
    unknown = [r for r in wanted if r not in known]
    to_add = [r for r in wanted if r in known]
    if not to_add:
        return ConfirmOut(added=0, already_on_the_shelf=0, unknown=unknown)
    try:
        added = await shelf.confirm(me.user_id, to_add)
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return ConfirmOut(added=added, already_on_the_shelf=len(to_add) - added, unknown=unknown)


@router.delete(
    "/v1/me/shelf/{register_number}", status_code=204, summary="Take a medicine off my shelf list"
)
async def remove_from_shelf(register_number: str, me: Pharmacist, shelf: Shelf) -> Response:
    await shelf.remove(me.user_id, register_number)
    return Response(status_code=204)
