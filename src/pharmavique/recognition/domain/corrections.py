"""What a misread name turned out to be, as people who picked the product said.

A person picks another product than the first one offered. The word that was read and the brand
they chose are kept, and nothing else of the photo: no picture, no other line, no strength. A word
is kept only when it is spelled like the brand chosen. That is what a misreading looks like, and it
keeps out other things written on a prescription: of eleven full names of people tried, none is
that near to any of the 8,897 registered names (2026-12-24).

A correction only offers a product for the person to choose. It never makes a line sure.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from pharmavique.recognition.domain.scans import MatchCandidate, brand_letters
from pharmavique.shared_kernel.names import brand_words

PEOPLE_NEEDED = 3  # before a correction is offered to someone who did not make it
MIN_LETTERS, MAX_LETTERS = 4, 60
_MAX_CHANGED = 3  # at most one letter in three may differ


@dataclass(frozen=True, slots=True)
class Correction:
    word: str  # the letters that were read, without spaces, marks and numbers
    brand: str  # the brand part of the chosen product's name, as it is searched


def word_read(name: str) -> str:
    """The key a read name is kept and looked up by."""
    return brand_letters(name)


def _changes(a: str, b: str) -> int:
    """How many letters to add, drop or replace to turn one word into the other."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        above, row = row, [i]
        for j, y in enumerate(b, 1):
            row.append(min(above[j] + 1, row[-1] + 1, above[j - 1] + (x != y)))
    return row[-1]


def correction(name_read: str, *chosen_names: str | None) -> Correction | None:
    """What to keep when a person chose a product (by its Arabic and English names) for a name that
    was read, or None when there is nothing to learn: the word is already the brand or a part of
    it, or it is not spelled like it."""
    word = word_read(name_read)
    if not MIN_LETTERS <= len(word) <= MAX_LETTERS:
        return None
    near: list[tuple[int, str]] = []
    for name in filter(None, chosen_names):
        brand = brand_letters(name)
        if not brand:
            continue
        if brand.startswith(word) or word.startswith(brand):
            return None
        longest = max(len(word), len(brand))
        if longest <= MAX_LETTERS and (changes := _changes(word, brand)) * _MAX_CHANGED <= longest:
            near.append((changes, " ".join(w for w in brand_words(name) if not w[0].isdigit())))
    return Correction(word, min(near)[1]) if near else None


def offered(mine: str | None, people: Mapping[str, int]) -> tuple[str, ...]:
    """The brands to offer for a word: the person's own choice, then what enough people chose."""
    agreed = sorted((b for b, n in people.items() if n >= PEOPLE_NEEDED), key=lambda b: -people[b])
    return tuple(dict.fromkeys([*([mine] if mine else []), *agreed]))


def is_of_brand(candidate: MatchCandidate, brand: str) -> bool:
    letters = brand_letters(brand)
    names = (candidate.trade_name_en, candidate.trade_name_ar)
    return any(brand_letters(name) == letters for name in names if name)
