"""Keep the dates of saved medicines, and turn the ones that are near into alerts."""

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Protocol
from uuid import uuid4

from pharmavique.shared_kernel.ports import Clock
from pharmavique.watchlist.domain.family import Person
from pharmavique.watchlist.domain.model import Alert
from pharmavique.watchlist.domain.reminders import (
    STAGES,
    DatedMedicine,
    checked_date,
    market_day,
    reminder_id,
    stage_due,
)


class MedicineDate(StrEnum):
    EXPIRES_ON = "expires_on"
    BUY_AGAIN_ON = "buy_again_on"


class ReminderStore(Protocol):
    async def set_dates(
        self,
        who: Person,
        register_number: str,
        dates: Mapping[MedicineDate, date | None],
        at: datetime,
    ) -> bool:
        """Change only the dates given (None clears one). False when the medicine is not saved."""
        ...

    async def dated_medicines(self, first: date, last: date) -> list[DatedMedicine]:
        """Everyone's current medicines with a date in these days. For the reminder job only,
        never for an API caller."""
        ...

    async def add_alert(self, alert: Alert) -> bool: ...


class ReminderService:
    def __init__(self, store: ReminderStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    async def set_dates(
        self, who: Person, register_number: str, dates: Mapping[MedicineDate, date | None]
    ) -> bool:
        checked = {which: checked_date(value) for which, value in dates.items()}
        return await self._store.set_dates(who, register_number.strip(), checked, self._clock.now())

    async def remind(self) -> int:
        """Make the alerts that are due and return how many are new."""
        now = self._clock.now()
        today = market_day(now)
        new = 0
        for dated in await self._store.dated_medicines(today, today + timedelta(days=max(STAGES))):
            stage = stage_due(dated, today)
            if stage is None:
                continue
            new += await self._store.add_alert(
                Alert(
                    id=uuid4(),
                    user_id=dated.who.user_id,
                    kind=dated.kind,
                    register_number=dated.register_number,
                    event_id=reminder_id(dated, stage),
                    occurred_at=now,
                    details={"date": dated.on.isoformat()},
                    created_at=now,
                    read_at=None,
                    member_id=dated.who.member_id,
                )
            )
        return new
