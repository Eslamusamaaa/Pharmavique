"""The people one account keeps medicines for, and `person`: whose medicines a request is about.

Every address about medicines and allergies takes `?person=<id>`. Left out, it is the account
holder. An id that is not a member of the caller's account is a 404, and nothing falls back to the
holder: a check against the wrong person's allergies would be worse than no answer.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from pharmavique.bootstrap.api_auth import current_principal
from pharmavique.bootstrap.features import Features, get_features, require_feature
from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.principal import Principal
from pharmavique.watchlist.application.family import FamilyService
from pharmavique.watchlist.domain.family import MAX_LABEL, MAX_MEMBERS, Member, Person

router = APIRouter(
    prefix="/v1/me/people", tags=["me"], dependencies=[Depends(require_feature("family"))]
)

Me = Annotated[Principal, Depends(current_principal)]


def get_family(request: Request) -> FamilyService:
    service: FamilyService | None = request.app.state.family
    if service is None:
        raise HTTPException(status_code=503, detail="saved medicines are not configured")
    return service


async def find_person(
    request: Request, user_id: UUID, person: UUID | None, features: Features
) -> Person:
    if person is None:
        return Person(user_id)
    found = await get_family(request).person(user_id, person) if features.family else None
    if found is None:
        raise HTTPException(status_code=404, detail="this person is not in your account")
    return found


async def whose(
    request: Request,
    me: Me,
    features: Annotated[Features, Depends(get_features)],
    person: Annotated[UUID | None, Query(description="a family member; none is me")] = None,
) -> Person:
    return await find_person(request, me.user_id, person, features)


Who = Annotated[Person, Depends(whose)]
Family = Annotated[FamilyService, Depends(get_family)]


class LabelIn(BaseModel):
    label: str = Field(min_length=1, max_length=2 * MAX_LABEL)  # trimmed, then checked


class MemberOut(BaseModel):
    id: UUID
    label: str


class PeopleOut(BaseModel):
    items: list[MemberOut]  # beside the account holder
    max: int = MAX_MEMBERS


def _out(member: Member) -> MemberOut:
    return MemberOut(id=member.id, label=member.label)


@router.get("", response_model=PeopleOut, summary="The people I keep medicines for, beside me")
async def people(me: Me, family: Family) -> PeopleOut:
    return PeopleOut(items=[_out(m) for m in await family.members(me.user_id)])


@router.post("", response_model=MemberOut, status_code=201, summary="Add a person")
async def add_person(body: LabelIn, me: Me, family: Family) -> MemberOut:
    try:
        return _out(await family.add(me.user_id, body.label))
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.patch("/{person}", status_code=204, summary="Change the name I gave a person")
async def rename_person(person: UUID, body: LabelIn, me: Me, family: Family) -> Response:
    try:
        found = await family.rename(me.user_id, person, body.label)
    except InvariantViolation as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    if not found:
        raise HTTPException(status_code=404, detail="this person is not in your account")
    return Response(status_code=204)


@router.delete(
    "/{person}", status_code=204, summary="Remove a person with their medicines and allergies"
)
async def remove_person(person: UUID, me: Me, family: Family) -> Response:
    if not await family.remove(me.user_id, person):
        raise HTTPException(status_code=404, detail="this person is not in your account")
    return Response(status_code=204)
