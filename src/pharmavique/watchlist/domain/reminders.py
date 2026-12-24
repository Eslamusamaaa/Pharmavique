"""Reminders of two dates a person may keep with a saved medicine: when their box expires, and when
they want to buy it again.

A reminder states the date and nothing else: no dose, and nothing about whether to keep taking the
medicine. The job that sends them runs once a week, so "7 days before" means within the last week.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid5

from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.watchlist.domain.family import Person
from pharmavique.watchlist.domain.model import AlertKind

STAGES = (7, 30)  # days before the date, the nearest first
MARKET_TIME = timezone(timedelta(hours=3))  # Saudi Arabia, no summer time
_EARLIEST, _LATEST = date(2000, 1, 1), date(2099, 12, 31)
_NAMESPACE = UUID("5b0c4a0e-6f0e-4b52-9d51-0b7f7f1f2a31")


@dataclass(frozen=True, slots=True)
class DatedMedicine:
    who: Person
    register_number: str
    kind: AlertKind  # EXPIRY_SOON or BUY_AGAIN_SOON
    on: date
    set_at: datetime  # when the person wrote this date


def market_day(moment: datetime) -> date:
    return moment.astimezone(MARKET_TIME).date()


def checked_date(value: date | None) -> date | None:
    """A date in the past is allowed (the box in their hand may have expired); a typo is not."""
    if value is not None and not _EARLIEST <= value <= _LATEST:
        raise InvariantViolation("enter a date between 2000 and 2099")
    return value


def stage_due(dated: DatedMedicine, today: date) -> int | None:
    """Which reminder is due today (7 or 30 days before), if any.

    The early one is only for a date written before its day: someone who has just typed a date
    three weeks away knows it.
    """
    left = (dated.on - today).days
    if left < 0:
        return None
    stage = next((s for s in STAGES if left <= s), None)
    if stage is None or stage == STAGES[0]:
        return stage
    return stage if market_day(dated.set_at) < dated.on - timedelta(days=stage) else None


def reminder_id(dated: DatedMedicine, stage: int) -> UUID:
    """The same for every run, so a reminder is made once however often the job runs."""
    member = f"|{dated.who.member_id}" if dated.who.member_id else ""
    return uuid5(
        _NAMESPACE,
        f"{dated.who.user_id}{member}|{dated.register_number}|{dated.kind.value}|{dated.on.isoformat()}|{stage}",
    )
