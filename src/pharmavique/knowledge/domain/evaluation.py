"""How the RAG evaluation checks generated questions and scores retrieval and answers (ADR-027).

A golden question is written by a model from one stored chunk, together with a quote of the chunk
that answers it. The quote must really be in the chunk, so no question rests on a fact the model
made up. Retrieval is then scored by the rank of the first relevant chunk (the source chunk or one
with the same text), and answers by a judge's verdict, read strictly from its JSON.
"""

import json
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Literal

_JSON = re.compile(r"\{.*\}", re.DOTALL)
_SPACE = re.compile(r"\s+")
# A quote this long inside the question gives the answer away: the test would only be string
# matching, not retrieval.
LONGEST_QUOTE_IN_QUESTION = 25
Correctness = Literal["yes", "partial", "no"]


@dataclass(frozen=True, slots=True)
class GeneratedQuestion:
    question_en: str
    question_ar: str
    answer_span: str


@dataclass(frozen=True, slots=True)
class RetrievalScores:
    count: int
    hits: dict[int, float]  # share of questions with a relevant chunk in the first k
    mrr: float  # mean of 1 / rank of the first relevant chunk (0 when none came back)


@dataclass(frozen=True, slots=True)
class AnswerVerdict:
    correct: Correctness
    unsupported: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MissingVerdict:
    """The verdict on a question about a medicine that is in none of our sources."""

    admits_not_found: bool
    invented: tuple[str, ...]


def _flat(text: str) -> str:
    return _SPACE.sub(" ", text).strip().casefold()


def _json(reply: str) -> dict[str, Any] | None:
    match = _JSON.search(reply)
    if match is None:
        return None
    try:
        body = json.loads(match.group(0))
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _text(body: dict[str, Any], key: str) -> str:
    value = body.get(key)
    return value.strip() if isinstance(value, str) else ""


def _strings(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list):
        return None
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def parse_generated(reply: str, passage: str) -> GeneratedQuestion | None:
    """The question the model wrote, or None when it cannot be checked against the passage."""
    body = _json(reply)
    if body is None:
        return None
    found = GeneratedQuestion(
        _text(body, "question_en"), _text(body, "question_ar"), _text(body, "answer_span")
    )
    if not (found.question_en and found.question_ar and found.answer_span):
        return None
    span = _flat(found.answer_span)
    if span not in _flat(passage):
        return None
    if len(span) >= LONGEST_QUOTE_IN_QUESTION and (
        span in _flat(found.question_en) or span in _flat(found.question_ar)
    ):
        return None
    return found


def first_relevant_rank(retrieved: Sequence[str], relevant: Collection[str]) -> int | None:
    """The 1-based rank of the first relevant chunk id, None when none was retrieved."""
    for rank, chunk_id in enumerate(retrieved, start=1):
        if chunk_id in relevant:
            return rank
    return None


def score_ranks(ranks: Sequence[int | None], cuts: Sequence[int]) -> RetrievalScores:
    count = len(ranks)
    if count == 0:
        return RetrievalScores(0, dict.fromkeys(cuts, 0.0), 0.0)
    hits = {cut: sum(1 for r in ranks if r is not None and r <= cut) / count for cut in cuts}
    mrr = sum(1 / r for r in ranks if r is not None) / count
    return RetrievalScores(count, hits, mrr)


def parse_answer_verdict(reply: str) -> AnswerVerdict | None:
    body = _json(reply)
    if body is None:
        return None
    correct = body.get("correct")
    unsupported = _strings(body.get("unsupported"))
    if correct not in ("yes", "partial", "no") or unsupported is None:
        return None
    return AnswerVerdict(correct, unsupported)


def parse_missing_verdict(reply: str) -> MissingVerdict | None:
    body = _json(reply)
    if body is None:
        return None
    admits = body.get("admits_not_found")
    invented = _strings(body.get("invented"))
    if not isinstance(admits, bool) or invented is None:
        return None
    return MissingVerdict(admits, invented)
