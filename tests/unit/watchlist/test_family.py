"""The labels of family members, and how many an account holds."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.watchlist.application.family import FamilyService
from pharmavique.watchlist.domain.family import (
    MAX_LABEL,
    MAX_MEMBERS,
    Member,
    Person,
    checked_label,
)

NOW = datetime(2026, 12, 24, tzinfo=UTC)
ME = uuid4()


class Clock:
    def now(self) -> datetime:
        return NOW


class Store:
    def __init__(self) -> None:
        self.rows: list[tuple[UUID, Member]] = []

    async def members(self, user_id: UUID) -> list[Member]:
        return [m for u, m in self.rows if u == user_id]

    async def add_member(self, user_id: UUID, member: Member) -> None:
        self.rows.append((user_id, member))

    async def rename_member(self, user_id: UUID, member_id: UUID, label: str) -> None:
        self.rows = [(u, Member(m.id, label, m.added_at)) for u, m in self.rows]

    async def remove_member(self, user_id: UUID, member_id: UUID) -> bool:
        raise NotImplementedError


@pytest.mark.parametrize("label", ["", "   ", "x" * (MAX_LABEL + 1), "a\u0000b", "..."])
def test_a_label_that_names_nobody_is_refused(label: str) -> None:
    with pytest.raises(InvariantViolation):
        checked_label(label, [])


def test_a_label_is_trimmed_and_tells_people_apart() -> None:
    mother = Member(uuid4(), "أمي", NOW)
    assert checked_label("  أبو   محمد ", [mother]) == "أبو محمد"
    with pytest.raises(InvariantViolation):
        checked_label("امي", [mother])


async def test_an_account_holds_eight_people_beside_its_holder() -> None:
    family = FamilyService(Store(), Clock())
    for number in range(MAX_MEMBERS):
        await family.add(ME, f"person {number}")
    with pytest.raises(InvariantViolation):
        await family.add(ME, "one more")
    await family.add(uuid4(), "another account")


async def test_a_member_may_keep_their_own_name_and_only_my_members_are_found() -> None:
    family = FamilyService(Store(), Clock())
    mother = await family.add(ME, "Mother")

    assert await family.rename(ME, mother.id, "MOTHER") is True
    assert await family.rename(uuid4(), mother.id, "x") is False
    assert await family.person(ME, mother.id) == Person(ME, mother.id)
    assert await family.person(uuid4(), mother.id) is None
