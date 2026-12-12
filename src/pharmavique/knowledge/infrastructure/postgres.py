"""PostgreSQL chunk store over the `knowledge` schema (ADR-006).

`replace` makes a list's chunks exactly the given ones in one transaction. A chunk whose id (a hash
of its list, row and text) is unchanged keeps its vector, so a rebuild never forces a re-embed of
text that did not change. The word-frequency view is refreshed after the write, concurrently, so a
document search running at the same time is never blocked by it (RAG 16).
"""

import logging
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.knowledge.domain.chunks import Chunk
from pharmavique.knowledge.domain.retrieval import Passage

_UPSERT = text(
    """
    INSERT INTO knowledge.chunk (chunk_id, list_name, row_key, position, title, text, source_ref,
        snapshot_id, fetched_at, trust, ocr, published, register_numbers, updated_at)
    VALUES (:chunk_id, :list_name, :row_key, :position, :title, :text, :source_ref,
        :snapshot_id, :fetched_at, :trust, :ocr, :published, :register_numbers, now())
    ON CONFLICT (chunk_id) DO UPDATE SET
        position = EXCLUDED.position, title = EXCLUDED.title, source_ref = EXCLUDED.source_ref,
        snapshot_id = EXCLUDED.snapshot_id, fetched_at = EXCLUDED.fetched_at,
        trust = EXCLUDED.trust, ocr = EXCLUDED.ocr, published = EXCLUDED.published,
        register_numbers = EXCLUDED.register_numbers, updated_at = now()
    """
)
_DELETE_GONE = text(
    "DELETE FROM knowledge.chunk WHERE list_name = :list_name AND NOT (chunk_id = ANY(:ids))"
)


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


_log = logging.getLogger(__name__)


class PostgresChunkStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def replace(self, list_name: str, chunks: Sequence[Chunk]) -> None:
        async with self._session_factory() as session, session.begin():
            await self._upsert(session, chunks)
            await session.execute(
                _DELETE_GONE,
                {"list_name": list_name, "ids": [chunk.chunk_id for chunk in chunks]},
            )
        await self._refresh_words()

    async def add(self, list_name: str, chunks: Sequence[Chunk]) -> None:
        """Upsert only: every other chunk of the list stays, and so does its vector."""
        async with self._session_factory() as session, session.begin():
            await self._upsert(session, [c for c in chunks if c.list_name == list_name])
        await self._refresh_words()

    async def count(self, list_name: str) -> int:
        async with self._session_factory() as session:
            result = await session.execute(
                text("SELECT count(*) FROM knowledge.chunk WHERE list_name = :list_name"),
                {"list_name": list_name},
            )
            return int(result.scalar_one())

    async def _refresh_words(self) -> None:
        """`CONCURRENTLY` cannot run in a transaction, and fails on a view never filled: then the
        plain refresh, which blocks searches only for that one time."""
        async with self._session_factory() as session:
            connection = await session.connection(
                execution_options={"isolation_level": "AUTOCOMMIT"}
            )
            try:
                await connection.execute(_REFRESH_WORDS_CONCURRENTLY)
            except DBAPIError:
                _log.warning("word frequencies refreshed without CONCURRENTLY")
                await connection.execute(_REFRESH_WORDS)

    async def row_keys(self, list_name: str) -> set[str]:
        async with self._session_factory() as session:
            result = await session.execute(
                text("SELECT DISTINCT row_key FROM knowledge.chunk WHERE list_name = :list_name"),
                {"list_name": list_name},
            )
            return {str(row[0]) for row in result}

    @staticmethod
    async def _upsert(session: AsyncSession, chunks: Sequence[Chunk]) -> None:
        if not chunks:
            return
        await session.execute(
            _UPSERT,
            [
                {
                    "chunk_id": chunk.chunk_id,
                    "list_name": chunk.list_name,
                    "row_key": chunk.row_key,
                    "position": chunk.position,
                    "title": chunk.title,
                    "text": chunk.text,
                    "source_ref": chunk.source_ref,
                    "snapshot_id": chunk.snapshot_id,
                    "fetched_at": _when(chunk.fetched_at),
                    "trust": chunk.trust,
                    "ocr": chunk.ocr,
                    "published": chunk.published,
                    "register_numbers": list(chunk.register_numbers),
                }
                for chunk in chunks
            ],
        )


# ---- vectors and retrieval --------------------------------------------------------------------
_MISSING = text(
    """
    SELECT chunk_id, title || E'\n' || text AS body FROM knowledge.chunk
    WHERE embedding IS NULL OR embedding_model IS DISTINCT FROM :model
    ORDER BY list_name, row_key, position
    LIMIT :limit
    """
)
_SAVE = text(
    """
    UPDATE knowledge.chunk SET embedding = CAST(:vector AS halfvec), embedding_model = :model
    WHERE chunk_id = :chunk_id
    """
)
_BY_VECTOR = text(
    """
    SELECT chunk_id, list_name, title, text, source_ref, published, register_numbers, ocr,
           row_key, position, trust, fetched_at
    FROM knowledge.chunk
    WHERE embedding_model = :model
      AND (cardinality(CAST(:numbers AS text[])) = 0
           OR register_numbers && CAST(:numbers AS text[]))
      AND (cardinality(CAST(:lists AS text[])) = 0 OR list_name = ANY(CAST(:lists AS text[])))
    ORDER BY embedding <=> CAST(:vector AS halfvec)
    LIMIT :limit
    """
)
_ITERATIVE_SCAN = text("SET LOCAL hnsw.iterative_scan = strict_order")
# The index's default breadth (40) missed nearest passages: 70% of English questions found the
# right one in the first 6, against 83% at 200 (evaluation 2026-12-03, root cause C).
_EF_SEARCH = text("SET LOCAL hnsw.ef_search = 200")
# Any of the query's words, English or Arabic, stemmed: a question is not a phrase. Each word
# weighs by its rarity (the BM25 inverse document frequency): a drug name in 2 chunks counts far
# more than "patient" in 68% of them (evaluation 2026-12-06). The title-weighted rank breaks ties.
_BY_TEXT = text(
    """
    WITH words AS (
        SELECT word FROM unnest(tsvector_to_array(to_tsvector('english', :query))) AS word
        UNION  -- the Arabic stemmer keeps English stop words, so only for Arabic words
        SELECT word FROM unnest(tsvector_to_array(to_tsvector('arabic', :query))) AS word
        WHERE word ~ '[^[:ascii:]]'
    ), total AS (
        SELECT count(*)::float AS n FROM knowledge.chunk
    ), weighted AS (
        SELECT f.word, ln(1 + (total.n - f.chunks + 0.5) / (f.chunks + 0.5)) AS weight,
               CAST(quote_literal(f.word) AS tsquery) AS one
        FROM words JOIN knowledge.word_frequency f ON f.word = words.word, total
    ), scored AS (
        SELECT c.chunk_id, sum(weighted.weight) AS score
        FROM weighted JOIN knowledge.chunk_search s ON s.words @@ weighted.one
        JOIN knowledge.chunk c ON c.chunk_id = s.chunk_id
        WHERE (cardinality(CAST(:numbers AS text[])) = 0
               OR c.register_numbers && CAST(:numbers AS text[]))
          AND (cardinality(CAST(:lists AS text[])) = 0
               OR c.list_name = ANY(CAST(:lists AS text[])))
        GROUP BY c.chunk_id
        ORDER BY score DESC, c.chunk_id  -- chunks with the same words tie: the same ones each time
        LIMIT :limit * 5
    )
    SELECT c.chunk_id, c.list_name, c.title, c.text, c.source_ref, c.published,
           c.register_numbers, c.ocr, c.row_key, c.position, c.trust, c.fetched_at
    FROM scored JOIN knowledge.chunk c ON c.chunk_id = scored.chunk_id
        JOIN knowledge.chunk_search s ON s.chunk_id = scored.chunk_id
    ORDER BY scored.score DESC,
             ts_rank_cd(s.words, plainto_tsquery('english', :query)) DESC, c.chunk_id
    LIMIT :limit
    """
)
_REFRESH_WORDS = text("REFRESH MATERIALIZED VIEW knowledge.word_frequency")
_REFRESH_WORDS_CONCURRENTLY = text(
    "REFRESH MATERIALIZED VIEW CONCURRENTLY knowledge.word_frequency"
)

# A name, not a question: its words together and in order, in English or Arabic.
_BY_NAME = text(
    """
    WITH q AS (
        SELECT CAST(nullif(concat_ws(' | ',
            nullif(CAST(phraseto_tsquery('english', :name) AS text), ''),
            nullif(CAST(phraseto_tsquery('arabic', :name) AS text), '')
        ), '') AS tsquery) AS words
    )
    SELECT c.chunk_id, c.list_name, c.title, c.text, c.source_ref, c.published,
           c.register_numbers, c.ocr, c.row_key, c.position, c.trust, c.fetched_at
    FROM knowledge.chunk_search s JOIN knowledge.chunk c ON c.chunk_id = s.chunk_id, q
    WHERE q.words IS NOT NULL AND s.words @@ q.words
    ORDER BY ts_rank_cd(s.words, q.words) DESC, c.chunk_id
    LIMIT :limit
    """
)


def _vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(f"{value:.7g}" for value in vector) + "]"


def _passage(row: Any) -> Passage:
    return Passage(
        chunk_id=row.chunk_id,
        list_name=row.list_name,
        title=row.title,
        text=row.text,
        source_ref=row.source_ref,
        published=row.published,
        register_numbers=tuple(row.register_numbers or ()),
        ocr=bool(row.ocr),
        row_key=row.row_key,
        position=row.position,
        trust=row.trust,
        fetched_at=row.fetched_at.isoformat() if row.fetched_at else None,
    )


class PostgresChunkVectors:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def missing(self, model: str, limit: int) -> list[tuple[str, str]]:
        async with self._session_factory() as session:
            rows = (await session.execute(_MISSING, {"model": model, "limit": limit})).all()
        return [(row.chunk_id, row.body) for row in rows]

    async def save(self, model: str, vectors: Sequence[tuple[str, list[float]]]) -> None:
        if not vectors:
            return
        async with self._session_factory() as session, session.begin():
            await session.execute(
                _SAVE,
                [
                    {"chunk_id": chunk_id, "vector": _vector_literal(vector), "model": model}
                    for chunk_id, vector in vectors
                ],
            )


class PostgresPassageSearch:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def by_vector(
        self,
        model: str,
        vector: list[float],
        register_numbers: Sequence[str],
        limit: int,
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        params = {
            "model": model,
            "vector": _vector_literal(vector),
            "numbers": list(register_numbers),
            "limit": limit,
            "lists": list(lists),
        }
        async with self._session_factory() as session, session.begin():
            # the HNSW index filters after its scan: keep scanning until enough rows pass
            await session.execute(_ITERATIVE_SCAN)
            await session.execute(_EF_SEARCH)
            rows = (await session.execute(_BY_VECTOR, params)).all()
        return [_passage(row) for row in rows]

    async def by_text(
        self, query: str, register_numbers: Sequence[str], limit: int, lists: Sequence[str] = ()
    ) -> list[Passage]:
        params = {
            "query": query,
            "numbers": list(register_numbers),
            "limit": limit,
            "lists": list(lists),
        }
        async with self._session_factory() as session:
            rows = (await session.execute(_BY_TEXT, params)).all()
        return [_passage(row) for row in rows]

    async def by_name(self, name: str, limit: int) -> list[Passage]:
        async with self._session_factory() as session:
            rows = (await session.execute(_BY_NAME, {"name": name, "limit": limit})).all()
        return [_passage(row) for row in rows]


_LABEL_SECTIONS = text(
    """
    SELECT split_part(split_part(row_key, ':', 1), '@', 1) AS key, row_key, title, text,
           source_ref
    FROM knowledge.chunk
    WHERE list_name = :list_name
      AND split_part(row_key, ':', 2) = :field
      AND split_part(split_part(row_key, ':', 1), '@', 1) = ANY(:keys)
    ORDER BY key, row_key, position
    """
)


class PostgresLabelSections:
    """One section of the stored US labels, by ingredient key: its title, its pieces in order and
    its page. A key with labels for several uses gets the label of any use (row key without
    `@`), else the first."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def sections(
        self, list_name: str, field: str, keys: Collection[str]
    ) -> dict[str, tuple[str, tuple[str, ...], str]]:
        if not keys:
            return {}
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    _LABEL_SECTIONS, {"list_name": list_name, "field": field, "keys": list(keys)}
                )
            ).all()
        chosen: dict[str, str] = {}
        for row in rows:  # the label of any use if there is one, else the first
            any_use = "@" not in row.row_key.split(":", 1)[0]
            if row.key not in chosen or (any_use and "@" in chosen[row.key].split(":", 1)[0]):
                chosen[row.key] = row.row_key
        found: dict[str, tuple[str, tuple[str, ...], str]] = {}
        for row in rows:
            if chosen.get(row.key) == row.row_key:
                title, texts, ref = found.get(row.key, (row.title, (), row.source_ref))
                found[row.key] = (title, (*texts, row.text), ref)
        return found
