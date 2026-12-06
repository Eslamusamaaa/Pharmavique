"""Hybrid retrieval of cited passages: vector similarity and full-text search, fused by rank.

The documents are English. The assistant writes the search words in English, and the user's own
words (in Arabic, say) are searched by meaning beside them, so neither language is lost
(evaluation report 2026-12-03, root cause C).

Text search always runs, so retrieval still works without an embedding key or when the provider is
down (ADR-005: fall back instead of failing). Nothing is generated here; passages are returned as
they are stored, each with its official source.
"""

from collections.abc import Sequence
from dataclasses import replace

from pharmavique.knowledge.application.ports import Embedder, PassageSearch
from pharmavique.knowledge.domain.retrieval import Passage, excerpt, fuse, gather

CANDIDATES = 20
# The word search counts half as much as a search by meaning: measured on the evaluation's 150
# questions (2026-12-03), equal weight pulled the right passage out of the first 6 for one English
# question in ten, and half weight kept every gain it brings with the English query.
TEXT_WEIGHT = 0.5
# What the assistant reads of one passage: more is refused by the free model plans (six passages
# of 1,200 characters made one call of 12,500 tokens). The part holding the query's words is kept.
PASSAGE_CHARS = 800


def assemble(
    rankings: Sequence[Sequence[Passage]],
    weights: Sequence[float],
    words: str,
    limit: int,
    chars: int = PASSAGE_CHARS,
) -> list[Passage]:
    """The passages the assistant reads: the rankings fused, neighbouring pieces of one section
    joined in one place, and of each the part holding most of `words`."""
    ranked = fuse(*rankings, limit=CANDIDATES, weights=weights)
    return [
        replace(found, text=excerpt(found.text, words, chars)) for found in gather(ranked, limit)
    ]


class RetrievePassages:
    def __init__(self, search: PassageSearch, embedder: Embedder | None) -> None:
        self._search = search
        self._embedder = embedder

    async def search(
        self,
        query: str,
        register_numbers: Sequence[str] = (),
        limit: int = 6,
        question: str = "",
    ) -> list[Passage]:
        """Passages for `query` (the search words, in the documents' language) and, when given,
        `question` (the user's own words, in any language): both are searched by meaning, the
        query also by its words, and the rankings are fused."""
        texts = [query]
        if question.strip() and question.strip() != query.strip():
            texts.append(question.strip())
        rankings: list[list[Passage]] = []
        if self._embedder is not None:
            try:
                vectors = await self._embedder.embed(texts)
                for vector in vectors:
                    rankings.append(
                        await self._search.by_vector(
                            self._embedder.model, vector, register_numbers, CANDIDATES
                        )
                    )
            except Exception:
                rankings = []
        weights = [1.0] * len(rankings) + [TEXT_WEIGHT]
        rankings.append(await self._search.by_text(query, register_numbers, CANDIDATES))
        return assemble(rankings, weights, " ".join(texts), limit)

    async def named(self, name: str, limit: int = 6) -> list[Passage]:
        """Passages that name `name` as written: a brand not registered here is named in the
        label of its ingredient. Not searched by meaning, which finds whatever reads alike."""
        cleaned = " ".join(name.split())
        return await self._search.by_name(cleaned, limit) if cleaned else []
