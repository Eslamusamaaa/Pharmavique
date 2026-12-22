"""Fakes that must satisfy the ports; mypy checks the conformance, pytest checks the behavior."""

from datetime import UTC, datetime

from pharmavique.shared_kernel.ports import Clock


class FixedClock:
    def __init__(self, moment: datetime) -> None:
        self._moment = moment

    def now(self) -> datetime:
        return self._moment


def test_fixed_clock_satisfies_clock_port() -> None:
    clock: Clock = FixedClock(datetime(2026, 1, 1, tzinfo=UTC))

    assert clock.now().utcoffset() is not None
