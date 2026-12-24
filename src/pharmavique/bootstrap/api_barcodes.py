"""The barcode on a box: which product it is, as far as people confirmed.

The app reads the code on the phone and sends the product number only; the serial number of the box
never leaves it. No model is asked and no picture is sent.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from pharmavique.bootstrap.api_auth import current_principal
from pharmavique.bootstrap.api_drugs import DISCLAIMER, ProductOut, _product, get_catalog
from pharmavique.bootstrap.features import require_feature
from pharmavique.catalog.contracts.queries import CatalogQueries
from pharmavique.recognition.application.barcodes import BarcodeService
from pharmavique.recognition.domain.barcodes import BarcodeMatch, BarcodeStatus
from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal

router = APIRouter(
    prefix="/v1/recognition/barcodes",
    tags=["recognition"],
    dependencies=[Depends(require_feature("barcode"))],
)


def get_barcodes(request: Request) -> BarcodeService:
    service: BarcodeService | None = request.app.state.barcodes
    if service is None:
        raise HTTPException(status_code=503, detail="the database is not configured")
    return service


Me = Annotated[Principal, Depends(current_principal)]
Barcodes = Annotated[BarcodeService, Depends(get_barcodes)]
Catalog = Annotated[CatalogQueries, Depends(get_catalog)]


class BarcodeIn(BaseModel):
    gtin: str = Field(min_length=8, max_length=14)
    register_number: str = Field(min_length=1, max_length=40)


class BarcodeOut(BaseModel):
    gtin: str
    status: BarcodeStatus
    # the link between a barcode and a registration number comes from people, not from SFDA
    trust: str = "unofficial_unverified"
    product: ProductOut | None
    disclaimer: str = DISCLAIMER


async def _out(match: BarcodeMatch, catalog: CatalogQueries) -> BarcodeOut:
    number = match.register_number
    cards = await catalog.get_cards(Market.SA, [number]) if number else ()
    if not cards:  # nobody confirmed it, people disagree, or the registry no longer has it
        return BarcodeOut(gtin=match.gtin, status=BarcodeStatus.UNKNOWN, product=None)
    return BarcodeOut(gtin=match.gtin, status=match.status, product=_product(cards[0]))


@router.get("/{gtin}", response_model=BarcodeOut, summary="Which product a barcode is")
async def look_up(gtin: str, _: Me, barcodes: Barcodes, catalog: Catalog) -> BarcodeOut:
    try:
        match = await barcodes.look_up(gtin)
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return await _out(match, catalog)


@router.post("", response_model=BarcodeOut, summary="Say which product a barcode is")
async def confirm(body: BarcodeIn, me: Me, barcodes: Barcodes, catalog: Catalog) -> BarcodeOut:
    number = body.register_number.strip()
    if not await catalog.get_cards(Market.SA, [number]):
        raise HTTPException(status_code=404, detail="no such product in the registry")
    try:
        match = await barcodes.confirm(me.user_id, body.gtin, number)
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return await _out(match, catalog)
