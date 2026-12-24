"""Add, rename and remove the family members of an account."""

from typing import Protocol
from uuid import UUID, uuid4

from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.ports import Clock
from pharmavique.watchlist.domain.family import MAX_MEMBERS, Member, Person, checked_label


class MemberStore(Protocol):
    async def members(self, user_id: UUID) -> list[Member]: ...

    async def add_member(self, user_id: UUID, member: Member) -> None: ...

    async def rename_member(self, user_id: UUID, member_id: UUID, label: str) -> None: ...

    async def remove_member(self, user_id: UUID, member_id: UUID) -> bool:
        """Deletes the member's medicines, allergies and alerts too."""
        ...


class FamilyService:
    def __init__(self, store: MemberStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    async def members(self, user_id: UUID) -> list[Member]:
        return await self._store.members(user_id)

    async def person(self, user_id: UUID, member_id: UUID) -> Person | None:
        """The member as a person, or None when this account has no such member."""
        for member in await self._store.members(user_id):
            if member.id == member_id:
                return Person(user_id, member_id, member.label)
        return None

    async def add(self, user_id: UUID, label: str) -> Member:
        others = await self._store.members(user_id)
        if len(others) >= MAX_MEMBERS:
            raise InvariantViolation(f"an account holds at most {MAX_MEMBERS} people")
        member = Member(uuid4(), checked_label(label, others), self._clock.now())
        await self._store.add_member(user_id, member)
        return member

    async def rename(self, user_id: UUID, member_id: UUID, label: str) -> bool:
        """False when this account has no such member."""
        members = await self._store.members(user_id)
        if all(m.id != member_id for m in members):
            return False
        clean = checked_label(label, [m for m in members if m.id != member_id])
        await self._store.rename_member(user_id, member_id, clean)
        return True

    async def remove(self, user_id: UUID, member_id: UUID) -> bool:
        return await self._store.remove_member(user_id, member_id)
