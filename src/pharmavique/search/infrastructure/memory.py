"""In-memory search index: the reference adapter.

It scores with the pure-Python trigram code, so the same ranking can be tested and evaluated
without a database. The Postgres adapter must agree with it.
"""

from collections.abc import Sequence

from pharmavique.search.application.ports import IndexHit
from pharmavique.search.domain.documents import ProductKey, SearchDocument
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.trigrams import similarity

INGREDIENT_WEIGHT = 0.9  # a match on an ingredient counts a little less than one on a name


def best_term(document: SearchDocument, text: str) -> tuple[float, str]:
    """The best score of `text` against the document's terms, and that term (on a tie, the one
    first in text order, as the Postgres adapter picks it)."""
    scored = [(similarity(text, name), name) for name in document.names]
    if document.ingredients:
        scored.append(
            (INGREDIENT_WEIGHT * similarity(text, document.ingredients), document.ingredients)
        )
    return min(scored, key=lambda pair: (-pair[0], pair[1]), default=(0.0, ""))


class InMemorySearchIndex:
    def __init__(self) -> None:
        self._documents: dict[ProductKey, SearchDocument] = {}

    def __len__(self) -> int:
        return len(self._documents)

    async def upsert(self, documents: Sequence[SearchDocument]) -> None:
        for document in documents:
            self._documents[document.key] = document

    async def find_exact(
        self, market: Market, register_number: str, include_withdrawn: bool
    ) -> list[IndexHit]:
        wanted = register_number.strip().casefold()
        return [
            IndexHit(key=document.key, score=1.0)
            for document in self._documents.values()
            if document.key.market is market
            and document.key.register_number.casefold() == wanted
            and (include_withdrawn or not document.withdrawn)
        ]

    async def find_similar(
        self,
        market: Market,
        text: str,
        limit: int,
        min_score: float,
        include_withdrawn: bool,
    ) -> list[IndexHit]:
        scored = [
            IndexHit(document.key, *best_term(document, text))
            for document in self._documents.values()
            if document.key.market is market and (include_withdrawn or not document.withdrawn)
        ]
        kept = [hit for hit in scored if hit.score >= min_score]
        kept.sort(key=lambda hit: (-hit.score, hit.key.register_number))
        return kept[:limit]
