"""Barcodes of boxes: which numbers are valid, and when a product may be named from one."""

from collections.abc import Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from pharmavique.recognition.application.barcodes import BarcodeService
from pharmavique.recognition.domain.barcodes import BarcodeStatus, normalize_gtin
from pharmavique.shared_kernel.errors import InvariantViolation

GTIN = "06281234567895"  # made for these tests; only its check digit matters
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


class Clock:
    def now(self) -> datetime:
        return NOW


class Store:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, UUID], str] = {}

    async def counts(self, gtin: str) -> Mapping[str, int]:
        found: dict[str, int] = {}
        for (number, _), register in self.rows.items():
            if number == gtin:
                found[register] = found.get(register, 0) + 1
        return found

    async def confirm(self, user_id: UUID, gtin: str, register_number: str, at: datetime) -> None:
        self.rows[(gtin, user_id)] = register_number

    async def forget(self, user_id: UUID) -> None:
        self.rows = {k: v for k, v in self.rows.items() if k[1] != user_id}


@pytest.fixture
def service() -> BarcodeService:
    return BarcodeService(Store(), Clock())


@pytest.mark.parametrize(
    ("read", "number"),
    [
        (GTIN, GTIN),
        ("6281234567895", GTIN),  # the 13 digits under a line barcode are the same number
        ("4006381333931", "04006381333931"),
        ("96385074", "00000096385074"),
    ],
)
def test_a_product_number_is_kept_with_fourteen_digits(read: str, number: str) -> None:
    assert normalize_gtin(read) == number


@pytest.mark.parametrize(
    "read",
    [
        "06281234567894",  # a wrong check digit: misread
        "",
        "0000000000000",
        "628123456789",  # twelve digits, but not a valid number
        "06281234567895123",
        "٠٦٢٨١٢٣٤٥٦٧٨٩٥",
        "abc",
    ],
)
def test_a_number_that_was_misread_is_refused(read: str) -> None:
    with pytest.raises(InvariantViolation):
        normalize_gtin(read)


async def test_a_barcode_nobody_confirmed_names_no_product(service: BarcodeService) -> None:
    match = await service.look_up(GTIN)

    assert (match.status, match.register_number) == (BarcodeStatus.UNKNOWN, None)


async def test_one_person_is_a_possibility_and_two_confirm_it(service: BarcodeService) -> None:
    first = uuid4()
    await service.confirm(first, GTIN, "1-1")
    await service.confirm(first, "6281234567895", "1-1")  # the same person again counts once
    once = await service.look_up(GTIN)

    await service.confirm(uuid4(), GTIN, "1-1")
    twice = await service.look_up(GTIN)

    assert (once.status, once.register_number) == (BarcodeStatus.POSSIBLE, "1-1")
    assert (twice.status, twice.register_number) == (BarcodeStatus.CONFIRMED, "1-1")


async def test_people_who_disagree_name_no_product(service: BarcodeService) -> None:
    for register in ("1-1", "1-1", "2-2"):
        await service.confirm(uuid4(), GTIN, register)

    match = await service.look_up(GTIN)

    assert (match.status, match.register_number) == (BarcodeStatus.UNKNOWN, None)


async def test_a_person_can_correct_their_own_choice(service: BarcodeService) -> None:
    me = uuid4()
    await service.confirm(me, GTIN, "1-1")
    await service.confirm(me, GTIN, "2-2")

    assert (await service.look_up(GTIN)).register_number == "2-2"


async def test_deleting_the_account_takes_its_confirmations(service: BarcodeService) -> None:
    me = uuid4()
    await service.confirm(me, GTIN, "1-1")
    await service.forget(me)

    assert (await service.look_up(GTIN)).status is BarcodeStatus.UNKNOWN
