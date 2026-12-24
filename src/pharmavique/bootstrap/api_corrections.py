"""Learning from corrections: may we keep them, and one correction.

The app sends the name that was read and the product the person chose instead. The server keeps the
word and the brand only when the person agreed and the word is spelled like the brand.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from pharmavique.bootstrap.api_auth import current_principal
from pharmavique.bootstrap.api_drugs import get_catalog
from pharmavique.bootstrap.features import require_feature
from pharmavique.catalog.contracts.queries import CatalogQueries
from pharmavique.recognition.application.corrections import CorrectionService
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.principal import Principal

router = APIRouter(
    prefix="/v1/recognition/corrections",
    tags=["recognition"],
    dependencies=[Depends(require_feature("corrections"))],
)


def get_corrections(request: Request) -> CorrectionService:
    service: CorrectionService | None = request.app.state.corrections
    if service is None:
        raise HTTPException(status_code=503, detail="the database is not configured")
    return service


Me = Annotated[Principal, Depends(current_principal)]
Corrections = Annotated[CorrectionService, Depends(get_corrections)]


class ConsentOut(BaseModel):
    agreed: bool | None  # null: never asked


class ConsentIn(BaseModel):
    agreed: bool


class CorrectionIn(BaseModel):
    name_read: str = Field(min_length=1, max_length=200)
    register_number: str = Field(min_length=1, max_length=40)


class CorrectionOut(BaseModel):
    kept: bool


@router.get("/consent", response_model=ConsentOut, summary="May my corrections be kept")
async def consent(me: Me, corrections: Corrections) -> ConsentOut:
    return ConsentOut(agreed=await corrections.agreed(me.user_id))


@router.put("/consent", status_code=204, summary="Agree or not; a no deletes what was kept")
async def set_consent(body: ConsentIn, me: Me, corrections: Corrections) -> Response:
    await corrections.answer(me.user_id, body.agreed)
    return Response(status_code=204)


@router.post("", response_model=CorrectionOut, summary="A read name was another product")
async def correct(
    body: CorrectionIn,
    me: Me,
    corrections: Corrections,
    catalog: Annotated[CatalogQueries, Depends(get_catalog)],
) -> CorrectionOut:
    cards = await catalog.get_cards(Market.SA, [body.register_number.strip()])
    if not cards:
        raise HTTPException(status_code=404, detail="no such product in the registry")
    names = (cards[0].trade_name_en, cards[0].trade_name_ar)
    return CorrectionOut(kept=await corrections.learn(me.user_id, body.name_read, *names))
