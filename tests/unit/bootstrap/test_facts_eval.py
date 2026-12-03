"""The pure helpers of the structured-data evaluation: no database, no model."""

from pharmavique.bootstrap.facts_eval_cli import brand_groups, misspell, rate


def test_a_misspelling_swaps_two_letters_in_the_middle_of_the_name() -> None:
    assert misspell("PANADOL") == "PANDAOL"
    assert misspell("بانادول") == "بانداول"


def test_a_short_name_is_not_misspelt() -> None:
    assert misspell("ABC") is None


def test_brands_group_every_register_number_of_one_name() -> None:
    groups = brand_groups(
        [
            ("1", "PANADOL 500 MG TABLETS"),
            ("2", "Panadol 1 g tablets"),
            ("3", "MEXAT 25 MG/ML SOLUTION"),
        ]
    )

    assert groups == {"panadol": {"1", "2"}, "mexat": {"3"}}


def test_a_rate_names_the_count_and_the_share() -> None:
    assert rate(3, 4) == "3/4 (75%)"
    assert rate(0, 0) == "0/0"
