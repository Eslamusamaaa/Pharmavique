"""Every unit the registry writes is read into a dimension and a factor, and strengths compare by
value within one dimension, never across (evaluation report 2026-12-03, root cause D: 2,250 of
12,131 ingredient lines had a unit the old parser could not read, so their products could never
be called equivalent)."""

import pytest

from pharmavique.substitution.application.compare import parse_strength
from pharmavique.substitution.domain.equivalence import Finding, compare_strengths


def same(left: tuple[str, str], right: tuple[str, str]) -> Finding:
    a, b = parse_strength(*left), parse_strength(*right)
    assert a is not None
    assert b is not None
    return compare_strengths(a, b)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (("1", "g/l"), ("1", "mg/ml")),
        (("9", "g/l"), ("0.9", "% (W/V)")),  # saline: 0.9 % w/v is 9 g per litre
        (("1", "% (W/W)"), ("10", "mg/g")),
        (("10", "mg/g"), ("10000", "µg/g")),
        (("0.5", "mg/mg"), ("500", "mg/g")),
        (("2", "%"), ("2", "%")),
        (("1", "mmol/ml"), ("1000", "mmol/l")),
        (("1100", "kBq/ml"), ("1.1", "MBq/ml")),
        (("1", "million IU"), ("1000000", "IU")),
        (("40", "LfU"), ("40", "lfu")),  # a named unit compares with itself
        (("500", "µg"), ("0.5", "mg")),
        (("5", "U/ml"), ("5", "U/ml")),
    ],
)
def test_the_same_strength_in_other_units_is_the_same(
    left: tuple[str, str], right: tuple[str, str]
) -> None:
    assert same(left, right) is Finding.SAME


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (("1", "g/l"), ("2", "mg/ml")),
        (("1", "% (W/W)"), ("2", "% (W/W)")),
        (("40", "LfU"), ("41", "LfU")),
    ],
)
def test_another_value_in_one_dimension_is_different(
    left: tuple[str, str], right: tuple[str, str]
) -> None:
    assert same(left, right) is Finding.DIFFERENT


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (("1", "%"), ("1", "% (W/W)")),  # a plain % says neither mass nor volume
        (("1", "%"), ("10", "mg/ml")),
        (("500", "mg"), ("5", "%")),
        (("1", "% (W/V)"), ("10", "mg/g")),  # per volume against per mass
        (("100", "IU"), ("100", "U")),  # an international unit is not any unit
        (("1", "mEq"), ("1", "mmol")),  # needs the valence: never converted
        (("40", "LfU"), ("40", "DAgU")),
    ],
)
def test_strengths_in_other_dimensions_are_unknown_never_different(
    left: tuple[str, str], right: tuple[str, str]
) -> None:
    assert same(left, right) is Finding.UNKNOWN


@pytest.mark.parametrize("unit", ["µ/ml", "", "mg/", "mg/ml/g", "5 mg"])
def test_a_unit_that_cannot_be_read_without_guessing_gives_no_strength(unit: str) -> None:
    assert parse_strength("5", unit) is None
