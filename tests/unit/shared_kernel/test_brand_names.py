"""The brand part of a registry trade name drops every unit word that `quantities` knows, in
English and Arabic (evaluation report 2026-12-03: "مياكالسيك وحدة دولية/" was left as a brand)."""

import pytest

from pharmavique.shared_kernel.names import core_name


@pytest.mark.parametrize(
    ("name", "brand"),
    [
        ("مياكالسيك 100 وحدة دولية/", "مياكالسيك"),
        ("كلكسان 4000 وحده دوليه", "كلكسان"),
        ("XOFIGO 1100 kBq/ml Solution", "XOFIGO"),
        ("زيلومت 0.1 ميكروغرام", "زيلومت"),
        ("PANADOL EXTRA TAB", "PANADOL EXTRA"),
    ],
)
def test_unit_words_are_not_part_of_the_brand(name: str, brand: str) -> None:
    assert core_name(name) == brand
