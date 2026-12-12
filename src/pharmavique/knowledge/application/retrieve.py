"""Hybrid retrieval of cited passages: vector similarity and full-text search, fused by rank.

The documents are English. The assistant writes the search words in English, and the user's own
words (in Arabic, say) are searched by meaning beside them, so neither language is lost
(evaluation report 2026-12-03, root cause C).

A reranker then reads each candidate with the query and orders them by how well they answer it
(evaluation 2026-12-06). Text search always runs, and a reranker that fails leaves the search order,
so retrieval still works without an embedding key or a reranker (ADR-005: fall back instead of
failing); a failure is reported to the observer, so it is never silent (RAG 6, 7). Candidates with
the same text take one place (RAG 4). Nothing is generated here; passages are returned as they are
stored, each with its official source and trust level.
"""

import asyncio
import contextlib
from collections.abc import Sequence
from dataclasses import replace

from pharmavique.knowledge.application.ports import (
    Embedder,
    PassageSearch,
    Reranker,
    RetrievalObserver,
)
from pharmavique.knowledge.domain.retrieval import Passage, distinct, excerpt, fuse, gather

CANDIDATES = 20
# The word search counts as much as a search by meaning. It counted half while every word weighed
# the same (2026-12-03); once rare words weigh more it found the answer alone for 93% of English
# questions, and equal weight put it in what the assistant reads for 92% (86% at half weight) and
# 86% of Arabic ones (84%). More weight scored higher still, but the evaluation's questions borrow
# their passage's words, which favours the word search: equal weight is not tuned to that.
TEXT_WEIGHT = 1.0
# What the assistant reads of one passage: more is refused by the free model plans (six passages
# of 1,200 characters made one call of 12,500 tokens). The part holding the query's words is kept.
PASSAGE_CHARS = 800


def assemble(
    ranked: Sequence[Passage], words: str, limit: int, chars: int = PASSAGE_CHARS
) -> list[Passage]:
    """The passages the assistant reads from an ordered list of candidates: neighbouring pieces of
    one section joined in one place, and of each the part holding most of `words`."""
    return [
        replace(found, text=excerpt(found.text, words, chars)) for found in gather(ranked, limit)
    ]


async def rerank(
    reranker: Reranker | None,
    query: str,
    candidates: Sequence[Passage],
    observer: RetrievalObserver | None = None,
) -> list[Passage]:
    """`candidates` ordered by the reranker's score for `query`, best first; in their own order
    when there is no reranker or it fails (a daily allowance used up, the provider down)."""
    if reranker is None or not candidates:
        return list(candidates)
    try:
        scores = await reranker.scores(query, [f"{p.title}\n{p.text}" for p in candidates])
    except Exception as error:
        _failed(observer, "rerank", error)
        return list(candidates)
    if len(scores) != len(candidates):
        _failed(observer, "rerank", ValueError("score count"))
        return list(candidates)
    order = sorted(range(len(candidates)), key=lambda index: -scores[index])
    return [candidates[index] for index in order]


def _failed(observer: RetrievalObserver | None, stage: str, error: Exception) -> None:
    if observer is None:
        return
    with contextlib.suppress(Exception):  # reporting never breaks a search
        observer.stage_failed(stage, type(error).__name__)


class RetrievePassages:
    def __init__(
        self,
        search: PassageSearch,
        embedder: Embedder | None,
        reranker: Reranker | None = None,
        observer: RetrievalObserver | None = None,
    ) -> None:
        self._search = search
        self._embedder = embedder
        self._reranker = reranker
        self._observer = observer

    async def search(
        self,
        query: str,
        register_numbers: Sequence[str] = (),
        limit: int = 6,
        question: str = "",
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        """Passages for `query` (the search words, in the documents' language) and, when given,
        `question` (the user's own words, in any language): both are searched by meaning, the
        query also by its words, the rankings are fused and the candidates reranked. `lists`:
        only these official lists (none: all)."""
        texts = [query]
        if question.strip() and question.strip() != query.strip():
            texts.append(question.strip())
        # The word search and the searches by meaning run together (assistant speed plan D18).
        words, rankings = await asyncio.gather(
            self._search.by_text(query, register_numbers, CANDIDATES, lists),
            self._by_meaning(texts, register_numbers, lists),
        )
        weights = [1.0] * len(rankings) + [TEXT_WEIGHT]
        rankings.append(words)
        candidates = distinct(fuse(*rankings, limit=CANDIDATES, weights=weights))
        ranked = await rerank(self._reranker, query, candidates, self._observer)
        return assemble(ranked, " ".join(texts), limit)

    async def _by_meaning(
        self, texts: list[str], register_numbers: Sequence[str], lists: Sequence[str] = ()
    ) -> list[list[Passage]]:
        """One ranking per text, searched together; none when embedding or a search fails."""
        embedder = self._embedder
        if embedder is None:
            return []
        try:
            vectors = await embedder.embed(texts)
            found = await asyncio.gather(
                *(
                    self._search.by_vector(
                        embedder.model, vector, register_numbers, CANDIDATES, lists
                    )
                    for vector in vectors
                )
            )
        except Exception as error:
            _failed(self._observer, "embed", error)
            return []
        return list(found)

    async def named(self, name: str, limit: int = 6) -> list[Passage]:
        """Passages that name `name` as written: a brand not registered here is named in the
        label of its ingredient. Not searched by meaning, which finds whatever reads alike."""
        cleaned = " ".join(name.split())
        return await self._search.by_name(cleaned, limit) if cleaned else []
