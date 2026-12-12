"""Retrieved passages and how two ranked lists are fused (reciprocal rank fusion).

A passage is a chunk of an official document with everything needed to cite it. Retrieval never
rewrites text: the assistant quotes and cites passages as they are. What it reads of them is cut
to fit (a larger call is refused by the free model plans), so neighbouring pieces of one section
are joined and the part holding the query's words is kept, always as the document's own words.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

RRF_K = 60  # the usual constant: dampens the weight of the very top ranks


@dataclass(frozen=True, slots=True)
class Passage:
    chunk_id: str
    list_name: str
    title: str
    text: str
    source_ref: str
    published: str | None
    register_numbers: tuple[str, ...]
    ocr: bool
    row_key: str = ""  # the section of the document the chunk was cut from
    position: int = 0  # its order in that section
    # "official" (SFDA) or "unofficial_unverified" (a US label): a US label is not an SFDA
    # statement (RAG 10)
    trust: str = "official"
    fetched_at: str | None = None  # when the text was read from its source (RAG 18)


def distinct(passages: Sequence[Passage]) -> list[Passage]:
    """`passages` with a text met before (case and spaces ignored) kept once, at its first place:
    one letter linked from several rows, or repeated boilerplate, takes one place (RAG 4)."""
    seen: set[str] = set()
    kept: list[Passage] = []
    for passage in passages:
        key = " ".join(passage.text.casefold().split())
        if key in seen:
            continue
        seen.add(key)
        kept.append(passage)
    return kept


def fuse(*rankings: Sequence[Passage], limit: int, weights: Sequence[float] = ()) -> list[Passage]:
    """Order passages by the sum of weight / (k + rank) over the rankings they appear in; every
    ranking weighs 1 unless `weights` says otherwise."""
    scores: dict[str, float] = {}
    first_seen: dict[str, Passage] = {}
    for index, ranking in enumerate(rankings):
        weight = weights[index] if index < len(weights) else 1.0
        for rank, item in enumerate(ranking, start=1):
            scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + weight / (RRF_K + rank)
            first_seen.setdefault(item.chunk_id, item)
    order = sorted(scores, key=lambda chunk_id: -scores[chunk_id])
    return [first_seen[chunk_id] for chunk_id in order[:limit]]


def _join(left: str, right: str) -> str:
    """Two neighbouring pieces as one text: the overlap the chunking repeats is kept once."""
    for size in range(min(len(left), len(right)), 0, -1):
        whole_words = size == len(right) or right[size].isspace()
        long_enough = size >= _MIN_OVERLAP or " " in right[:size].strip()
        if whole_words and long_enough and left.endswith(right[:size]):
            return left + right[size:]
    return f"{left} {right}"


_MIN_OVERLAP = 8


def gather(ranked: Sequence[Passage], limit: int) -> list[Passage]:
    """The first `limit` places of a ranking, where a piece next to one already placed (same
    section, neighbouring position) joins it instead of taking a place of its own."""
    places: list[list[Passage]] = []
    for item in ranked:
        home = next(
            (
                group
                for group in places
                if item.row_key
                and group[0].list_name == item.list_name
                and group[0].row_key == item.row_key
                and any(abs(member.position - item.position) == 1 for member in group)
            ),
            None,
        )
        if home is not None:
            home.append(item)
        elif len(places) < limit:
            places.append([item])
    found = []
    for group in places:
        ordered = sorted(group, key=lambda member: member.position)
        text = ordered[0].text
        for member in ordered[1:]:
            text = _join(text, member.text)
        found.append(replace(group[0], text=text))
    return found


_TERM = re.compile(r"\w+")
_STEM = 5  # letters compared: "reactions" and "reaction" are one term
# Question words that say nothing about where the answer is.
_COMMON = frozenset(
    {
        "what", "which", "when", "where", "does", "should", "with", "from", "that", "this",
        "have", "been", "were", "will", "into", "than", "then", "they", "them", "their", "there",
        "about", "after", "before", "take", "taking", "used", "using", "patients", "patient",
        "drug", "drugs", "medicine", "risk", "risks", "associated",
    }
)  # fmt: skip
_SENTENCE = re.compile(r"(?<=[.!?;:])\s+|\n+")


def _terms(text: str) -> set[str]:
    return {
        word[:_STEM]
        for word in _TERM.findall(text.casefold())
        if len(word) >= 4 and word not in _COMMON
    }


def excerpt(text: str, query: str, size: int) -> str:
    """At most `size` characters of `text`, starting at a sentence: the window holding most of the
    query's words, the earliest of equals. The words are the text's own."""
    if len(text) <= size:
        return text
    wanted = _terms(query)
    starts = [0] + [m.end() for m in _SENTENCE.finditer(text) if m.end() < len(text)]
    best, best_score = 0, -1
    for start in starts:
        window = _window(text, start, size)
        score = len(wanted & _terms(window))
        if score > best_score:
            best, best_score = start, score
    return _window(text, best, size)


# A window cut short ends at its last sentence end when that keeps at least this share of it, so
# the model is not given half a sentence (RAG 12).
_KEEP_TO_SENTENCE = 0.6
_SENTENCE_END = re.compile(r"[.!?؟](?=\s)|\n")


def _window(text: str, start: int, size: int) -> str:
    window = text[start : start + size]
    if start + size >= len(text):
        return window
    ends = [m.end() for m in _SENTENCE_END.finditer(window + " ")]
    if ends and ends[-1] >= size * _KEEP_TO_SENTENCE:
        return window[: ends[-1]].rstrip()
    if " " in window:
        window = window.rsplit(" ", 1)[0]
    return window
