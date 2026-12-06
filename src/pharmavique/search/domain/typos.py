"""A name typed with a slip: in a word, two neighbouring letters swapped, or one letter missing,
extra or wrong.

The trigram score counts shared runs of three letters over the whole name, and one slip breaks up
to three of them: "FOLCIUM" scores 0.33 against FOLICUM and 0.39 against CALCIUM FOLINATE, so the
wrong product came first (evaluation 2026-12-03, root cause F). Here each typed word is compared
with the name's word in the same place, by the number of edits (optimal string alignment: a swap
counts one). Nothing here knows a medicine; it reads the words of whatever name the index found.
"""

from collections.abc import Collection

from pharmavique.shared_kernel.names import NAME_NOISE

# A slip allowed per word by the registry word's length: a short word is taken as written, because
# one letter turns it into another name ("ADOL", "ADAL").
_ONE_SLIP_FROM = 5
_TWO_SLIPS_FROM = 8


def edits(a: str, b: str) -> int:
    """Edits from `a` to `b`: a letter inserted, deleted or replaced, or two neighbours swapped."""
    previous: list[int] = []
    row = list(range(len(b) + 1))
    for i, char in enumerate(a, 1):
        before, previous, row = previous, row, [i] + [0] * len(b)
        for j, other in enumerate(b, 1):
            row[j] = min(
                previous[j] + 1,
                row[j - 1] + 1,
                previous[j - 1] + (char != other),
            )
            if i > 1 and j > 1 and char == b[j - 2] and a[i - 2] == other:
                row[j] = min(row[j], before[j - 2] + 1)
    return row[-1]


def _allowed(word: str) -> int:
    if len(word) >= _TWO_SLIPS_FROM:
        return 2
    return 1 if len(word) >= _ONE_SLIP_FROM else 0


def name_words(name: str) -> list[str]:
    """The words of a name in the search form that are compared: no numbers or form words."""
    return [w for w in name.split() if w not in NAME_NOISE and not any(c.isdigit() for c in w)]


def mistyped(typed: tuple[str, ...], name: str, known: Collection[str] = ()) -> bool:
    """Whether the name words `typed` are the first words of `name` (its numbers and form words
    skipped), in order, each within the slips its length allows, and at least one not as written.
    A typed word in `known` (a word of some registry name or ingredient) is taken as written: it is
    another name, not a slip ("INSULIN" is not a slip of "INSUTIN"). Both are in the search form."""
    words = name_words(name)
    if not typed or len(words) < len(typed):
        return False
    pairs = list(zip(typed, words, strict=False))
    if all(mine == theirs for mine, theirs in pairs):
        return False  # as written: the plain search already scores it
    return all(
        mine == theirs or (mine not in known and edits(mine, theirs) <= _allowed(theirs))
        for mine, theirs in pairs
    )
