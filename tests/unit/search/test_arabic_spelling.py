"""An Arabic brand typed with its long vowels left out or added is the same name; other letters,
or the same letters with other vowels, are another name."""

import pytest

from pharmavique.search.domain.arabic_names import other_long_vowels


@pytest.mark.parametrize(
    ("typed", "name", "same"),
    [
        (("بروفن",), "بروفين 400 ملجم", True),  # a long vowel left out
        (("بنادول",), "بانادول", True),
        (("زيرتيك",), "زيرتك 10 ملجم", True),  # one added
        (("بنادول", "اكسترا"), "بانادول اكسترا", True),
        (("بروفن",), "بارافون", False),  # the same consonants with other vowels
        (("بروفين",), "بروفين 400 ملجم", False),  # as written: not a spelling of it
        (("بروفن",), "بروفين", True),
        (("بروف",), "بروفين", False),  # a letter that is not a long vowel is missing
        (("دو",), "دوا", False),  # too short to tell
        (("panadol",), "بانادول", False),
        (("بنادول", "نايت"), "بانادول اكسترا", False),  # every word typed must be in the name
    ],
)
def test_a_name_typed_with_other_long_vowels(typed: tuple[str, ...], name: str, same: bool) -> None:
    assert other_long_vowels(typed, name) is same
