"""One reading of numbers, units and register numbers for every check (evaluation report,
2026-12-03, root cause A): a price written "25,697.15" is one number, and "42-222-10" is a register
number, wherever the text comes from."""

from decimal import Decimal

import pytest

from pharmavique.shared_kernel.quantities import (
    UNIT_WORDS,
    numbers_in,
    plain_amounts,
    register_numbers_in,
    unit_of,
)


def values(text: str) -> list[frozenset[Decimal]]:
    return [mention.values for mention in numbers_in(text)]


@pytest.mark.parametrize(
    "text",
    ["25697.15", "25,697.15", "٢٥٬٦٩٧٫١٥", "25 697.15", "25 697.15", "۲۵۶۹۷٫۱۵"],  # noqa: RUF001
)
def test_a_number_with_thousands_separators_is_read_as_one_number(text: str) -> None:
    assert Decimal("25697.15") in numbers_in(f"السعر {text} ريال")[0].values


@pytest.mark.parametrize(
    ("written", "plain"),
    [
        ("TOPFEROL 50,000 I.U.", "TOPFEROL 50000 IU"),
        ("D-Seul 50 000 IU", "D-Seul 50000 IU"),
        ("D-Seul 50\u202f000 IU", "D-Seul 50000 IU"),
        ("Divad 50.000 I.U capsule", "Divad 50000 IU capsule"),
        ("Glucophage 1,000 mg", "Glucophage 1000 mg"),
        ("Penicillin G 1,200,000 IU", "Penicillin G 1200000 IU"),
        ("\u0665\u0660\u066c\u0660\u0660\u0660 وحدة", "\u0665\u0660\u0660\u0660\u0660 وحدة"),
    ],
)
def test_an_amount_has_one_spelling(written: str, plain: str) -> None:
    assert plain_amounts(written) == plain


@pytest.mark.parametrize(
    "written",
    [
        "Euthyrox 0,025 mg",  # a decimal comma
        "Tazocin 3,375 g",  # and here: no medicine has 3,375 grams
        "Dilatrend 3.125 mg",
        "Zinc 10.000 mg",
        "Augmentin 1,5 g",
        "Panadol 2 500 mg",  # two tablets of 500 mg
        "MIRENA I.U.D",
    ],
)
def test_other_numbers_stay_as_written(written: str) -> None:
    assert plain_amounts(written) == written


def test_a_comma_before_one_or_two_digits_is_a_decimal_comma() -> None:
    assert values("1,5 mg") == [frozenset({Decimal("1.5")})]


def test_a_grouped_number_keeps_its_parts_as_other_readings() -> None:
    # "2 500 mg" may be 2500 mg or "2" then "500 mg": both readings are kept, never one guessed
    (mention,) = numbers_in("2 500 mg")
    assert {Decimal(2500), Decimal(2), Decimal(500)} <= mention.values


def test_numbers_in_a_list_stay_apart() -> None:
    assert values("1.5 mg, 2.5 mg") == [frozenset({Decimal("1.5")}), frozenset({Decimal("2.5")})]


def test_the_unit_after_a_number_is_named_whatever_its_spelling() -> None:
    units = [m.unit for m in numbers_in("500 ملجم و 5 مل و 0.1٪ و 100 وحدة دولية و 31 ر.س")]
    assert units == ["mg", "ml", "%", "iu", "sar"]


def test_a_number_without_a_unit_has_none() -> None:
    assert [m.unit for m in numbers_in("قرص 12 علبة")] == [None]


def test_unit_words_include_the_arabic_and_english_spellings() -> None:
    assert {"ملجم", "مجم", "mg", "وحدة", "وحده", "دولية", "دوليه", "iu", "%"} <= UNIT_WORDS
    assert unit_of("Mg") == "mg"
    assert unit_of("ميكروغرام") == "mcg"
    assert unit_of("panadol") is None


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("رقم التسجيل 42-222-10", ["42-222-10"]),
        ("register number 0801268887.", ["0801268887"]),
        ("٠٨٠١٢٦٨٨٨٧", ["0801268887"]),
        ("369-149-08 and 2107222331", ["369-149-08", "2107222331"]),
        ("call 920033360 or 1-800-123", []),
        ("12345678901", []),
    ],
)
def test_register_numbers_are_found_in_both_shapes(text: str, found: list[str]) -> None:
    assert register_numbers_in(text) == found
