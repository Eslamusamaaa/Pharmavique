"""A name typed with a slip in a word: two letters swapped, one missing, extra or wrong."""

import pytest

from pharmavique.search.domain.typos import edits, mistyped


@pytest.mark.parametrize(
    ("a", "b", "distance"),
    [
        ("folcium", "folicum", 1),  # two neighbouring letters swapped
        ("evitar", "evitr", 1),  # one missing
        ("evitar", "eviitar", 1),  # one extra
        ("evitar", "evitor", 1),  # one wrong
        ("evitar", "evitar", 0),
        ("eviatr", "evit", 2),
        ("folcium", "calcium", 2),
    ],
)
def test_edits_count_swaps_as_one(a: str, b: str, distance: int) -> None:
    assert edits(a, b) == distance


@pytest.mark.parametrize(
    ("typed", "name", "same"),
    [
        # evaluation 2026-12-03, root cause F: these lost to names sharing more letter triples
        (("folcium",), "folicum", True),
        (("eviatr",), "evitar 0 1 gel", True),
        (("adol", "erctal"), "adol rectal", True),
        (("acid", "haemdoialysis"), "acid haemodialysis", True),
        (("adol", "erctal"), "adol 125 mg rectal suppositories", True),  # numbers and forms skipped
        # the words in their order: "haemodialysis acid" is another name
        (("acid", "haemdoialysis"), "haemodialysis acid", False),
        (("folcium",), "calcium folinate", False),  # two letters wrong
        (("eviatr",), "evit", False),
        (("adol",), "adol rectal", False),  # as written: the plain search scores it
        (("adal",), "adol", False),  # a short word is taken as written
        (("lasix", "forte"), "lasix", False),  # more words typed than the name has
        ((), "adol", False),
        (("بنادول",), "بانادول", True),  # one letter missing, in Arabic too
    ],
)
def test_a_name_typed_with_one_slip_per_word(typed: tuple[str, ...], name: str, same: bool) -> None:
    assert mistyped(typed, name) is same


def test_a_word_the_registry_has_is_taken_as_written() -> None:
    assert not mistyped(("insulin",), "insutin", known={"insulin", "human", "insutin"})
    assert mistyped(("insulni",), "insulin", known={"insulin", "human"})
