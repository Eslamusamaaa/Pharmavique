"""Look a barcode up, and keep which product a person says it is.

Only the product number reaches this code. The serial number in the code belongs to one box, so the
app drops it on the phone and it is never sent.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Protocol
from uuid import UUID

from pharmavique.recognition.domain.barcodes import BarcodeMatch, match, normalize_gtin
from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.shared_kernel.ports import Clock


class BarcodeStore(Protocol):
    async def counts(self, gtin: str) -> Mapping[str, int]:
        """How many people confirmed each registration number for this barcode."""
        ...

    async def confirm(self, user_id: UUID, gtin: str, register_number: str, at: datetime) -> None:
        """Keep one choice a person: a later one replaces it."""
        ...

    async def forget(self, user_id: UUID) -> None: ...


class BarcodeService:
    def __init__(self, store: BarcodeStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    async def look_up(self, code: str) -> BarcodeMatch:
        gtin = normalize_gtin(code)
        return match(gtin, await self._store.counts(gtin))

    async def confirm(self, user_id: UUID, code: str, register_number: str) -> BarcodeMatch:
        number = register_number.strip()
        if not number or len(number) > 40:
            raise InvariantViolation("enter a register number")
        gtin = normalize_gtin(code)
        await self._store.confirm(user_id, gtin, number, self._clock.now())
        return match(gtin, await self._store.counts(gtin))

    async def forget(self, user_id: UUID) -> None:
        await self._store.forget(user_id)
