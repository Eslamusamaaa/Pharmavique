"""Keep what people correct, only from those who agreed, and offer it at the next scan."""

from collections.abc import Collection, Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pharmavique.recognition.domain.corrections import (
    Correction,
    correction,
    offered,
    word_read,
)
from pharmavique.shared_kernel.ports import Clock


class CorrectionStore(Protocol):
    async def agreed(self, user_id: UUID) -> bool | None:
        """What the person answered, or None when they were never asked."""
        ...

    async def answer(self, user_id: UUID, agreed: bool, at: datetime) -> None:
        """Keep the answer. A no also deletes every correction of the person."""
        ...

    async def keep(self, user_id: UUID, found: Correction, at: datetime) -> bool:
        """One brand a person and word: a later one replaces it. False without their agreement."""
        ...

    async def mine(self, user_id: UUID, words: Collection[str]) -> Mapping[str, str]: ...

    async def people(self, words: Collection[str]) -> Mapping[str, Mapping[str, int]]:
        """For each word, how many people chose each brand."""
        ...

    async def forget(self, user_id: UUID) -> None: ...


class CorrectionService:
    def __init__(self, store: CorrectionStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    async def agreed(self, user_id: UUID) -> bool | None:
        return await self._store.agreed(user_id)

    async def answer(self, user_id: UUID, agreed: bool) -> None:
        await self._store.answer(user_id, agreed, self._clock.now())

    async def learn(self, user_id: UUID, name_read: str, *chosen_names: str | None) -> bool:
        """Whether anything was kept."""
        found = correction(name_read, *chosen_names)
        if found is None:
            return False
        return await self._store.keep(user_id, found, self._clock.now())

    async def brands_for(
        self, user_id: UUID | None, names: Collection[str]
    ) -> dict[str, tuple[str, ...]]:
        """The brands to offer for each read name that has any."""
        words = {name: word_read(name) for name in names}
        asked = {word for word in words.values() if word}
        if not asked:
            return {}
        mine = await self._store.mine(user_id, asked) if user_id else {}
        people = await self._store.people(asked)
        found = {name: offered(mine.get(w), people.get(w, {})) for name, w in words.items()}
        return {name: brands for name, brands in found.items() if brands}

    async def forget(self, user_id: UUID) -> None:
        await self._store.forget(user_id)
