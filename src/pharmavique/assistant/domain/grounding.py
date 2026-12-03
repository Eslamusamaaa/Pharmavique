"""Whether each sentence of an answer is said by a source: decided by evidence that can be checked.

Evaluation report 2026-12-03, root cause B. The claim check used to ask a model for a bare list of
"unsupported" sentences: the same answer lost every sentence on one run and none on the next. Now
the model must copy, for each sentence it calls supported, the source text that says it, and that
text is looked up in the sources here. A sentence stays only on such a quote, or when it makes no
claim at all (advice to ask a pharmacist, a note); a strength, a price or a register number is
always a claim. A sentence that joins a supported part and an unsupported last clause loses only
that clause, and only when it really is the last clause of the sentence. The rules are pure and do
not know any medicine.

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
from pharmavique.shared_kernel.quantities import ascii_digits, numbers_in, register_numbers_in


class IncompleteVerdicts(ValueError):
    """The check did not give a verdict for every sentence."""


@dataclass(frozen=True, slots=True)
class Verdict:
    kind: str  # "supported", "partly", "unsupported" or "none" (no claim)
    quote: str  # for "supported" and "partly": the source text copied as written
    remove: str = ""  # for "partly": the last clause, which no source states


_NOT_TEXT = re.compile(r"[\W_]+")
_MIN_QUOTE = 4  # characters of text, marks and spaces aside


def _plain(text: str) -> str:
    """Letters and digits only, one space between words, lower case: JSON marks, punctuation and
    spacing never decide whether a quote is in a source."""
    return " ".join(_NOT_TEXT.sub(" ", ascii_digits(text).casefold()).split())


def quote_found(quote: str, sources: Sequence[str]) -> bool:
    wanted = _plain(quote)
    if len(wanted.replace(" ", "")) < _MIN_QUOTE:
        return False
    return any(wanted in _plain(source) for source in sources)


def _states_a_quantity(sentence: str) -> bool:
    return bool(register_numbers_in(sentence)) or any(
        mention.unit is not None for mention in numbers_in(sentence)
    )


def unsupported_sentences(
    sentences: Sequence[str], verdicts: Mapping[int, Verdict], sources: Sequence[str]
) -> list[str]:
    """The sentences no checked quote supports. `verdicts` is keyed by the sentence's number,
    from 1; a reply that leaves one out is incomplete, never read as "supported"."""
    missing = [n for n in range(1, len(sentences) + 1) if n not in verdicts]
    if missing:
        raise IncompleteVerdicts(f"no verdict for sentences {missing}")
    flagged: list[str] = []
    for number, sentence in enumerate(sentences, start=1):
        verdict = verdicts[number]
        if verdict.kind == "supported" and quote_found(verdict.quote, sources):
            continue
        if verdict.kind == "none" and not _states_a_quantity(sentence):
            continue
        if (
            verdict.kind == "partly"
            and quote_found(verdict.quote, sources)
            and trailing_clause(sentence, verdict.remove) is not None
        ):
            # the rest stays on its quote; only the last clause goes
            flagged.append(verdict.remove.strip())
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
