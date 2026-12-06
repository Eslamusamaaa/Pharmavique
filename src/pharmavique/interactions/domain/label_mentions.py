"""The sentence of a US label's drug-interactions section that names another ingredient.

DDInter has no record for 698 of the registry's 1,577 ingredients (dabigatran, candesartan and
others; evaluation 2026-12-03, root cause G). Their US labels often name the medicines they act
with. A mention is quoted as the label says it, with no severity: the label is the source, and the
reader sees the sentence. A sentence that says there is no interaction is not a mention.
"""

import re
from collections.abc import Iterable, Sequence

MIN_NAME = 4
QUOTE = 400  # characters of a quoted sentence at most
_SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z0-9(•])|\s+•\s+")
_NONE = re.compile(
    r"\bno (?:clinically )?(?:significant|relevant|meaningful|important) "
    r"(?:\w+ ){0,2}(?:interactions?|effects?|changes?)"
    r"|\b(?:did|does|do) not (?:affect|alter|change|influence|interact)"
    r"|\bno (?:\w+ ){0,2}interactions? (?:was|were|is|are|has been|have been)"
    r" (?:seen|observed|found)"
    r"|\bno dos(?:e|age|ing) (?:adjustment|change)s? (?:is|are) (?:needed|required|necessary)"
    r"|\b(?:does|do) not require (?:a |any )?dos(?:e|age|ing) (?:adjustment|change)",
    re.IGNORECASE,
)
# A name used for a measure or a class of drugs, not for the medicine: "calcium channel
# blocker", "serum calcium", "prothrombin time", "potassium levels".
_AS_MEASURE_AFTER = re.compile(
    r"\s*(?:-\s*)?(?:time|times|levels?|concentrations?|channels?|values?|homeostasis|balance"
    r"|excretion|metabolism|status|deficiency|loss|antagonists?|blockers?|inhibitors?)\b",
    re.IGNORECASE,
)
_AS_MEASURE_BEFORE = re.compile(
    r"\b(?:serum|plasma|blood|urinary|urine|ionized)\s+$", re.IGNORECASE
)


def _cut(sentence: str, at: int) -> str:
    if len(sentence) <= QUOTE:
        return sentence
    start = max(0, at - QUOTE // 2)
    end = min(len(sentence), start + QUOTE - 2)  # room for the two marks
    return (
        ("…" if start else "") + sentence[start:end].strip() + ("…" if end < len(sentence) else "")
    )


def mention(texts: Sequence[str], names: Iterable[str]) -> str | None:
    """The first sentence of `texts` that names one of `names` as a whole word and does not say
    there is no interaction, as written (cut to `QUOTE` characters around the name)."""
    patterns = [
        re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.IGNORECASE)
        for name in dict.fromkeys(n.strip() for n in names)
        if len(name) >= MIN_NAME
    ]
    if not patterns:
        return None
    for text in texts:
        for sentence in _SENTENCE.split(" ".join(text.split())):
            if _NONE.search(sentence):
                continue
            for pattern in patterns:
                for found in pattern.finditer(sentence):
                    if not (
                        _AS_MEASURE_AFTER.match(sentence, found.end())
                        or _AS_MEASURE_BEFORE.search(sentence[: found.start()])
                    ):
                        return _cut(sentence.strip(), found.start())
    return None
