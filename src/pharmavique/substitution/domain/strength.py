"""Strength value objects and exact unit normalization.

A strength is an amount (500 mg) or an amount per another (12.5 mg per ml, 10 mg per g). Every
unit has a dimension and a factor to the dimension's base unit, so 1 g/l and 1 mg/ml normalize to
the same value. Nothing is converted across dimensions: an international unit is not a unit, a
milliequivalent is not a millimole (that needs the valence), and a percent that does not say
"w/v" or "w/w" is only a percent. A unit the registry names that has no factor (LfU, PFU, ...) is
a dimension of its own and compares only with itself.

Normalization uses `Fraction`, so ratios such as 1 mg / 3 ml stay exact and equality is never
decided by rounding (evaluation report 2026-12-03, root cause D).
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from pharmavique.shared_kernel.errors import InvariantViolation


class Unit(StrEnum):
    MCG = "mcg"
    MG = "mg"
    G = "g"
    KG = "kg"
    MCL = "mcl"  # microlitre
    ML = "ml"
    L = "l"
    IU = "iu"  # international unit
    MILLION_IU = "million iu"
    UNIT = "u"  # a unit that is not said to be international
    MMOL = "mmol"
    MEQ = "meq"
    KBQ = "kbq"
    MBQ = "mbq"
    PERCENT = "%"  # with no basis: neither mass nor volume


class Dimension(StrEnum):
    MASS = "mass"  # base: mg
    VOLUME = "volume"  # base: ml
    INTERNATIONAL_UNIT = "international_unit"
    UNIT = "unit"
    AMOUNT = "amount"  # base: mmol
    EQUIVALENTS = "equivalents"  # base: meq
    ACTIVITY = "activity"  # base: kBq
    PERCENT = "percent"


_SCALE: dict[Unit, tuple[Dimension, Fraction]] = {
    Unit.MCG: (Dimension.MASS, Fraction(1, 1000)),
    Unit.MG: (Dimension.MASS, Fraction(1)),
    Unit.G: (Dimension.MASS, Fraction(1000)),
    Unit.KG: (Dimension.MASS, Fraction(1_000_000)),
    Unit.MCL: (Dimension.VOLUME, Fraction(1, 1000)),
    Unit.ML: (Dimension.VOLUME, Fraction(1)),
    Unit.L: (Dimension.VOLUME, Fraction(1000)),
    Unit.IU: (Dimension.INTERNATIONAL_UNIT, Fraction(1)),
    Unit.MILLION_IU: (Dimension.INTERNATIONAL_UNIT, Fraction(1_000_000)),
    Unit.UNIT: (Dimension.UNIT, Fraction(1)),
    Unit.MMOL: (Dimension.AMOUNT, Fraction(1)),
    Unit.MEQ: (Dimension.EQUIVALENTS, Fraction(1)),
    Unit.KBQ: (Dimension.ACTIVITY, Fraction(1)),
    Unit.MBQ: (Dimension.ACTIVITY, Fraction(1000)),
    Unit.PERCENT: (Dimension.PERCENT, Fraction(1)),
}


@dataclass(frozen=True, slots=True)
class NamedUnit:
    """A unit the source names with no known factor ("LfU", "PFU", "dose"): its own dimension."""

    name: str

    def __post_init__(self) -> None:
        if not self.name.strip() or self.name != " ".join(self.name.lower().split()):
            raise InvariantViolation("a named unit is written in lower case with single spaces")


AnyUnit = Unit | NamedUnit


def _scale(unit: AnyUnit) -> tuple[str, Fraction]:
    if isinstance(unit, NamedUnit):
        return f"named:{unit.name}", Fraction(1)
    dimension, factor = _SCALE[unit]
    return dimension.value, factor


@dataclass(frozen=True, slots=True)
class Quantity:
    amount: Decimal
    unit: AnyUnit

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            raise InvariantViolation("quantity amount must be a Decimal, never a float")
        if not self.amount.is_finite() or self.amount <= 0:
            raise InvariantViolation("quantity amount must be a finite number above zero")


@dataclass(frozen=True, slots=True)
class NormalizedStrength:
    """The value in the base unit of `dimension`, divided by the base unit of `per` if any."""

    dimension: str
    per: str | None
    value: Fraction


@dataclass(frozen=True, slots=True)
class Strength:
    """A total amount (for example 500 mg) or a ratio (for example 250 mg per 5 ml)."""

    numerator: Quantity
    per: Quantity | None = None

    def __post_init__(self) -> None:
        if self.per is not None and self.per.unit is Unit.PERCENT:
            raise InvariantViolation("a strength is never per percent")

    def normalized(self) -> NormalizedStrength:
        dimension, factor = _scale(self.numerator.unit)
        base = Fraction(self.numerator.amount) * factor
        if self.per is None:
            return NormalizedStrength(dimension, None, base)
        per_dimension, per_factor = _scale(self.per.unit)
        return NormalizedStrength(
            dimension, per_dimension, base / (Fraction(self.per.amount) * per_factor)
        )
