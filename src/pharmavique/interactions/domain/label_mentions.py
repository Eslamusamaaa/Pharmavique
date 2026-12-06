"""The sentence of a US label's drug-interactions section that names another ingredient.

DDInter has no record for 698 of the registry's 1,577 ingredients (dabigatran, candesartan and
others; evaluation 2026-12-03, root cause G). Their US labels often name the medicines they act
with. A mention is quoted as the label says it, with no severity: the label is the source, and the
reader sees the sentence. A sentence that says there is no interaction is not a mention.

A sample of 50 mentions reviewed 2026-12-06 had 12 wrong. Nine came from three causes handled here:
a sentence cut where the stored label pieces meet, other wordings of "no dose change", and a name
that is part of another term ("calcium free", "alanine transaminase", "FLUDARABINE PHOSPHATE").
A second sample of 50 added three: "no effect on", a laboratory test, and "calcium ions".
"""

import hashlib
import re
from collections.abc import Iterable, Sequence
from functools import lru_cache

from pharmavique.interactions.domain.names import SALT_WORDS

MIN_NAME = 4
QUOTE = 400  # characters of a quoted sentence at most
_SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z0-9(•])|\s+•\s+")
_NONE = re.compile(
    r"\bno (?:clinically )?(?:significant|relevant|meaningful|important) "
    r"(?:\w+ ){0,2}(?:interactions?|effects?|changes?)"
    r"|\b(?:did|does|do) not (?:affect|alter|change|influence|interact)"
    r"|\b(?:did|does|do) not (?:reveal|show|demonstrate|result in) (?:any |an? )?"
    r"(?:\w+ ){0,3}interactions?"
    r"|\bno (?:\w+ ){0,2}interactions? (?:was|were|is|are|has been|have been)"
    r" (?:seen|observed|found)"
    r"|\bno dos(?:e|age|ing) (?:adjustments?|changes?)(?: (?:is|are))?"
    r" (?:needed|required|necessary|recommended|warranted)"
    r"|\bdos(?:e|age|ing) (?:adjustments?|changes?) (?:is|are) not"
    r" (?:needed|required|necessary|recommended|warranted)"
    r"|\b(?:does|do) not require (?:a |any )?dos(?:e|age|ing) (?:adjustment|change)"
    r"|\b(?:had |has |was |were )?no effect on\b"
    # a sentence about a laboratory test names substances as what the test measures
    r"|\blaboratory tests?\b|\bassays?\b",
    re.IGNORECASE,
)
# A name used for a measure, a class of drugs or a test, not for the medicine: "calcium channel
# blocker", "serum calcium", "prothrombin time", "potassium levels", "calcium free phosphate
# binders", "phosphate-binding agents", "phosphate transport", "alanine transaminase",
# "radioactive iodine uptake", "calcium ions".
_AS_MEASURE_AFTER = re.compile(
    r"\s*(?:-\s*)?(?:time|times|levels?|concentrations?|channels?|values?|homeostasis|balance"
    r"|excretion|metabolism|status|deficiency|loss|antagonists?|blockers?|inhibitors?"
    r"|free|binding|binders?|transaminase|aminotransferase|uptake|transport|ions?)\b",
    re.IGNORECASE,
)
_AS_MEASURE_BEFORE = re.compile(
    r"\b(?:serum|plasma|blood|urinary|urine|ionized)\s+$", re.IGNORECASE
)
# A salt word right after another word belongs to that drug's name ("Fludarabine phosphate",
# "Prednisolone Sodium Phosphate"), unless that word only links it to the sentence.
_WORD_BEFORE = re.compile(r"([A-Za-z][A-Za-z-]*)\s+$")
_LINKING = frozenset(
    {
        "a", "an", "and", "any", "as", "both", "by", "contain", "containing", "contains",
        "dietary", "either", "elemental", "from", "high-dose", "in", "include", "includes",
        "including", "intravenous", "iv", "like", "nor", "of", "on", "or", "oral", "other",
        "plus", "such", "supplemental", "than", "the", "to", "using", "versus", "vs", "with",
    }
)  # fmt: skip
_JOIN_LOOK = 600  # characters at the end of a piece where the next piece may start


def _joined(texts: Sequence[str]) -> str:
    """The pieces of one section as one text. Stored pieces repeat up to 200 characters of the one
    before, at a word boundary, so a sentence may start in one and end in the next."""
    whole = ""
    for text in texts:
        piece = " ".join(text.split())
        if not whole:
            whole = piece
            continue
        tail = whole[-_JOIN_LOOK:]
        overlap = 0
        for size in range(min(len(tail), len(piece)), 0, -1):
            if (size == len(piece) or piece[size] == " ") and tail.endswith(piece[:size]):
                overlap = size
                break
        whole = f"{whole}{piece[overlap:]}" if overlap else f"{whole} {piece}"
    return whole


def _part_of_another_term(sentence: str, start: int, end: int, name: str) -> bool:
    if _AS_MEASURE_AFTER.match(sentence, end) or _AS_MEASURE_BEFORE.search(sentence[:start]):
        return True
    if name.lower() in SALT_WORDS:
        before = _WORD_BEFORE.search(sentence[:start])
        return before is not None and before.group(1).lower() not in _LINKING
    return False


def _cut(sentence: str, at: int) -> str:
    if len(sentence) <= QUOTE:
        return sentence
    start = max(0, at - QUOTE // 2)
    end = min(len(sentence), start + QUOTE - 2)  # room for the two marks
    return (
        ("…" if start else "") + sentence[start:end].strip() + ("…" if end < len(sentence) else "")
    )


@lru_cache(maxsize=4096)
def _readable(texts: tuple[str, ...]) -> tuple[str, tuple[str, ...]]:
    """A section's text in lower case and its sentences that do not say there is no interaction:
    worked out once per section, since every pair of the registry may read the same label."""
    whole = _joined(texts)
    return whole.lower(), tuple(s for s in _SENTENCE.split(whole) if not _NONE.search(s))


@lru_cache(maxsize=16384)
def _whole_word(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.IGNORECASE)


def mention(texts: Sequence[str], names: Iterable[str]) -> str | None:
    """The first sentence of `texts` (the pieces of one section, in order) that names one of
    `names` as a whole word, as the medicine, and does not say there is no interaction, as written
    (cut to `QUOTE` characters around the name)."""
    lower, sentences = _readable(tuple(texts))
    wanted = [
        n
        for n in dict.fromkeys(n.strip() for n in names)
        if len(n) >= MIN_NAME and n.lower() in lower
    ]
    if not wanted:
        return None
    patterns = [(name, _whole_word(name)) for name in wanted]
    for sentence in sentences:
        for name, pattern in patterns:
            for found in pattern.finditer(sentence):
                if not _part_of_another_term(sentence, found.start(), found.end(), name):
                    return _cut(sentence.strip(), found.start())
    return None


def quote_id(quote: str) -> str:
    """A short fingerprint of a quoted sentence: a judgement holds only for the sentence it read."""
    return hashlib.sha256(" ".join(quote.split()).encode("utf-8")).hexdigest()[:16]
