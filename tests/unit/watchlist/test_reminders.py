"""Reminders of the dates people write for their own boxes: about 30 and about 7 days before."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4, uuid5

import pytest

from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.watchlist.application.reminders import MedicineDate, ReminderService
from pharmavique.watchlist.domain.family import Person
from pharmavique.watchlist.domain.model import Alert, AlertKind
from pharmavique.watchlist.domain.reminders import (
    DatedMedicine,
    market_day,
    reminder_id,
    stage_due,
)

EXPIRY = date(2027, 3, 31)
LONG_AGO = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
ME = uuid4()


def dated(on: date = EXPIRY, set_at: datetime = LONG_AGO, user: UUID = ME) -> DatedMedicine:
    return DatedMedicine(Person(user), "1", AlertKind.EXPIRY_SOON, on, set_at)


@pytest.mark.parametrize(
    ("days_left", "stage"),
    [(31, None), (30, 30), (24, 30), (8, 30), (7, 7), (1, 7), (0, 7), (-1, None)],
)
def test_the_reminder_that_is_due(days_left: int, stage: int | None) -> None:
    assert stage_due(dated(), EXPIRY - timedelta(days=days_left)) == stage


def test_a_date_typed_three_weeks_before_is_not_repeated_at_once() -> None:
    today = EXPIRY - timedelta(days=21)
    typed = datetime(today.year, today.month, today.day, 8, 0, tzinfo=UTC)

    assert stage_due(dated(set_at=typed), today) is None
    assert stage_due(dated(set_at=typed), EXPIRY - timedelta(days=5)) == 7


def test_the_day_is_the_day_in_saudi_arabia() -> None:
    assert market_day(datetime(2027, 3, 30, 22, 0, tzinfo=UTC)) == date(2027, 3, 31)


class Store:
    def __init__(self, *rows: DatedMedicine) -> None:
        self.rows = rows
        self.made: list[Alert] = []
        self.dates: Mapping[MedicineDate, date | None] = {}

    async def set_dates(
        self,
        who: Person,
        register_number: str,
        dates: Mapping[MedicineDate, date | None],
        at: datetime,
    ) -> bool:
        self.dates = dates
        return True

    async def dated_medicines(self, first: date, last: date) -> list[DatedMedicine]:
        return [r for r in self.rows if first <= r.on <= last]

    async def add_alert(self, alert: Alert) -> bool:
        if any((a.user_id, a.event_id) == (alert.user_id, alert.event_id) for a in self.made):
            return False
        self.made.append(alert)
        return True


class Clock:
    def __init__(self, today: date) -> None:
        self.today = today

    def now(self) -> datetime:
        return datetime(self.today.year, self.today.month, self.today.day, 9, 0, tzinfo=UTC)


async def test_weekly_runs_make_two_reminders_and_running_twice_makes_none_more() -> None:
    store, clock = Store(dated(), dated(user=uuid4())), Clock(date(2027, 1, 1))
    service = ReminderService(store, clock)
    made = []
    while clock.today <= EXPIRY + timedelta(days=14):
        made.append(await service.remind())
        assert await service.remind() == 0
        clock.today += timedelta(days=7)

    assert [n for n in made if n] == [2, 2]  # two people, twice each
    assert store.made[0].details == {"date": "2027-03-31"}
    assert store.made[0].kind is AlertKind.EXPIRY_SOON


async def test_a_new_date_is_a_new_reminder() -> None:
    today = EXPIRY - timedelta(days=3)
    store = Store(dated())
    await ReminderService(store, Clock(today)).remind()
    store.rows = (dated(on=EXPIRY + timedelta(days=1)),)

    assert await ReminderService(store, Clock(today)).remind() == 1


async def test_only_the_dates_given_are_changed_and_a_wrong_year_is_refused() -> None:
    store = Store()
    service = ReminderService(store, Clock(EXPIRY))

    await service.set_dates(Person(ME), "1", {MedicineDate.BUY_AGAIN_ON: None})
    assert store.dates == {MedicineDate.BUY_AGAIN_ON: None}
    with pytest.raises(InvariantViolation):
        await service.set_dates(Person(ME), "1", {MedicineDate.EXPIRES_ON: date(207, 3, 31)})


def test_two_people_with_the_same_box_get_a_reminder_each_and_mine_keeps_its_id() -> None:
    mine = dated()
    hers = replace(mine, who=Person(mine.who.user_id, uuid4()))

    assert reminder_id(mine, 7) != reminder_id(hers, 7)
    # as it was before there were family members: nobody is reminded again after the change
    before = f"{mine.who.user_id}|1|expiry_soon|{mine.on.isoformat()}|7"
    assert reminder_id(mine, 7) == uuid5(UUID("5b0c4a0e-6f0e-4b52-9d51-0b7f7f1f2a31"), before)
