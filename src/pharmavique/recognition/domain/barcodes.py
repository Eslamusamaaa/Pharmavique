"""The product number in a box's barcode (GTIN), and what people confirmed it is.

A GTIN is not SFDA's registration number, and no public source links the two (checked 2026-12-24).
So the link comes from people: someone scans a box, picks the product, and the pair is kept. Such a
pair is unofficial. One person is a possibility; two who agree confirm it; people who disagree name
no product, because a wrong medicine is worse than none.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from pharmavique.shared_kernel.errors import InvariantViolation

GTIN_LENGTHS = (8, 12, 13, 14)
CONFIRMATIONS_NEEDED = 2


class BarcodeStatus(StrEnum):
    UNKNOWN = "unknown"  # nobody confirmed it, or people disagree
    POSSIBLE = "possible"  # one person did: check the box
    CONFIRMED = "confirmed"


@dataclass(frozen=True, slots=True)
class BarcodeMatch:
    gtin: str
    status: BarcodeStatus
    register_number: str | None = None


def normalize_gtin(text: str) -> str:
    """The number with 14 digits. A misread one is refused by its check digit."""
    digits = text.strip()
    plain = digits.isascii() and digits.isdigit() and len(digits) in GTIN_LENGTHS
    if not plain or not int(digits):
        raise InvariantViolation("this is not a product barcode")
    number = digits.zfill(14)
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(number[:13]))
    if (10 - total % 10) % 10 != int(number[13]):
        raise InvariantViolation("the barcode was misread")
    return number


def match(gtin: str, confirmations: Mapping[str, int]) -> BarcodeMatch:
    """What a barcode is, from how many people confirmed each product for it."""
    if len(confirmations) != 1:
        return BarcodeMatch(gtin, BarcodeStatus.UNKNOWN)
    ((register_number, people),) = confirmations.items()
    sure = people >= CONFIRMATIONS_NEEDED
    status = BarcodeStatus.CONFIRMED if sure else BarcodeStatus.POSSIBLE
    return BarcodeMatch(gtin, status, register_number)
