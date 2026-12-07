"""Which sentences of an answer go, from the checking model's verdicts; and names no source gives.

The claim check model gives every sentence a verdict: "supported", "partly" (a supported part and an
unsupported last clause), "unsupported", or "none" (no claim: advice to ask a pharmacist, a note).
Its verdict decides (owner, 2026-12-07). Until then code looked the model's quote up in the sources
again and removed the sentence when it was not found; on the eval run of 2026-12-06 that lookup
removed the core sentence of 11 of the 13 wrong answers although the model had judged them right.
A "partly" sentence loses only its last clause, and only when it really is the last clause.

A second check needs no model: names. Inside an Arabic sentence every English word is a name or a
term (a sentence with any Arabic word is Arabic text); inside an English sentence a capitalised
word after the first is. Such a word that no source nor the question contains, in that form or
another form of the same word ("premedication" for "Premedicate"), was written from memory, and its
sentence goes even when the model check cannot run.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pharmavique.assistant.domain.clauses import trailing_clause
from pharmavique.assistant.domain.guardrails import split_sentences, without_listed_sentences


class IncompleteVerdicts(ValueError):
    """The check did not give a verdict for every sentence."""


@dataclass(frozen=True, slots=True)
class Verdict:
    kind: str  # "supported", "partly", "unsupported" or "none" (no claim)
    quote: str  # for "supported" and "partly": the source text the model points to
    remove: str = ""  # for "partly": the last clause, which no source states


_KEPT = frozenset({"supported", "none"})


def unsupported_sentences(sentences: Sequence[str], verdicts: Mapping[int, Verdict]) -> list[str]:
    """The sentences (or last clauses) the model did not call supported. `verdicts` is keyed by
    the sentence's number, from 1; a reply that leaves one out is incomplete, never read as
    "supported", and a verdict of any other kind removes its sentence."""
    missing = [n for n in range(1, len(sentences) + 1) if n not in verdicts]
    if missing:
        raise IncompleteVerdicts(f"no verdict for sentences {missing}")
    flagged: list[str] = []
    for number, sentence in enumerate(sentences, start=1):
        verdict = verdicts[number]
        if verdict.kind in _KEPT:
            continue
        if verdict.kind == "partly" and trailing_clause(sentence, verdict.remove) is not None:
            flagged.append(verdict.remove.strip())  # the rest of the sentence stays
            continue
        flagged.append(sentence)
    return flagged


# Sources an answer names by name (they are in no tool output as words of their own).
SOURCE_NAMES = frozenset(
    {"sfda", "dailymed", "openfda", "fda", "medic", "ddinter", "who", "moh", "nupco", "label"}
)
_LATIN_WORD = re.compile(r"[A-Za-z]{4,}")
_ARABIC = re.compile(r"[ء-ي]")


def _name_like(sentence: str) -> list[str]:
    words = _LATIN_WORD.findall(sentence)
    if _ARABIC.search(sentence):
        return words  # Latin words inside Arabic text are names or terms
    first = _LATIN_WORD.search(sentence)
    return [
        match.group(0)
        for match in _LATIN_WORD.finditer(sentence)
        if match.group(0)[0].isupper() and (first is None or match.start() != first.start())
    ]


# Another form of a known word ("premedication" for "Premedicate") shares all but its ending:
# a stem of at least this many letters, with at most `_ENDING` letters of the shorter word left.
_STEM = 7
_ENDING = 3


def _common_prefix(one: str, other: str) -> int:
    length = 0
    for a, b in zip(one, other, strict=False):
        if a != b:
            break
        length += 1
    return length


def _is_known(word: str, words: set[str], stems: Mapping[str, Sequence[str]]) -> bool:
    if word in words:
        return True
    if len(word) < _STEM:
        return False  # a short name must match exactly: "Xofix" is not "XOFIGO"
    for other in stems.get(word[:_STEM], ()):
        shared = _common_prefix(word, other)
        if shared >= _STEM and shared >= min(len(word), len(other)) - _ENDING:
            return True
    return False


def without_unknown_names(answer: str, known: Sequence[str]) -> str | None:
    """The answer without the sentences that hold a name no text of `known` (the tool outputs,
    the question, earlier turns) contains, in that form or another form of the same word; None
    when what is left is too short to stand."""
    words = {w.casefold() for text in known for w in _LATIN_WORD.findall(text)} | SOURCE_NAMES
    stems: dict[str, list[str]] = {}
    for word in words:
        if len(word) >= _STEM:
            stems.setdefault(word[:_STEM], []).append(word)
    flagged = [
        sentence
        for sentence in split_sentences(answer)
        if any(not _is_known(word.casefold(), words, stems) for word in _name_like(sentence))
    ]
    return without_listed_sentences(answer, flagged) if flagged else answer
