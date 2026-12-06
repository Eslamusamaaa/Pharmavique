"""PostgreSQL store over the `interactions` schema."""

from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.interactions.domain.records import (
    ContraindicationRecord,
    InteractionRecord,
    MentionVerdict,
)
from pharmavique.interactions.domain.severity import Severity

_UPSERT = text(
    """
    INSERT INTO interactions.pair (ingredient_a, ingredient_b, severity, source, source_ref,
        snapshot_id, fetched_at, trust)
    VALUES (:a, :b, :severity, :source, :source_ref, :snapshot_id, :fetched_at, :trust)
    ON CONFLICT (ingredient_a, ingredient_b, source) DO UPDATE SET
        severity = EXCLUDED.severity, source_ref = EXCLUDED.source_ref,
        snapshot_id = EXCLUDED.snapshot_id, fetched_at = EXCLUDED.fetched_at,
        trust = EXCLUDED.trust
    """
)
_PAIRS = text(
    """
    SELECT ingredient_a, ingredient_b, severity, source FROM interactions.pair
    WHERE ingredient_a = ANY(:keys) AND ingredient_b = ANY(:keys)
    """
)
_KNOWN = text(
    """
    SELECT ingredient_a AS key FROM interactions.pair WHERE ingredient_a = ANY(:keys)
    UNION
    SELECT ingredient_b FROM interactions.pair WHERE ingredient_b = ANY(:keys)
    """
)
_BATCH = 5_000


class PostgresInteractionStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def replace_source(
        self,
        source: str,
        records: Sequence[InteractionRecord],
        *,
        source_ref: str,
        snapshot_id: str,
        fetched_at: datetime,
        trust: str,
    ) -> None:
        """Make the source's pairs exactly `records`, in one transaction."""
        async with self._session_factory() as session, session.begin():
            await session.execute(
                text("DELETE FROM interactions.pair WHERE source = :source"), {"source": source}
            )
            for start in range(0, len(records), _BATCH):
                await session.execute(
                    _UPSERT,
                    [
                        {
                            "a": r.ingredient_a,
                            "b": r.ingredient_b,
                            "severity": r.severity.value,
                            "source": source,
                            "source_ref": source_ref,
                            "snapshot_id": snapshot_id,
                            "fetched_at": fetched_at,
                            "trust": trust,
                        }
                        for r in records[start : start + _BATCH]
                    ],
                )

    async def known(self, keys: Collection[str]) -> set[str]:
        async with self._session_factory() as session:
            result = await session.execute(_KNOWN, {"keys": list(keys)})
            return {row.key for row in result}

    async def pairs_among(self, keys: Collection[str]) -> list[InteractionRecord]:
        async with self._session_factory() as session:
            result = await session.execute(_PAIRS, {"keys": list(keys)})
            return [
                InteractionRecord(
                    row.ingredient_a,
                    row.ingredient_b,
                    Severity.from_source(row.severity),
                    row.source,
                )
                for row in result
            ]


_UPSERT_CONTRAINDICATION = text(
    """
    INSERT INTO interactions.contraindication (ingredient, disease, disease_id, label_text,
        source, source_ref, snapshot_id, fetched_at, trust)
    VALUES (:ingredient, :disease, :disease_id, :label_text, :source, :source_ref, :snapshot_id,
        :fetched_at, :trust)
    ON CONFLICT (ingredient, disease, source) DO UPDATE SET
        disease_id = EXCLUDED.disease_id, label_text = EXCLUDED.label_text,
        source_ref = EXCLUDED.source_ref, snapshot_id = EXCLUDED.snapshot_id,
        fetched_at = EXCLUDED.fetched_at, trust = EXCLUDED.trust
    """
)
_CONTRAINDICATIONS = text(
    """
    SELECT c.ingredient, c.disease, c.disease_id, c.label_text, c.source,
           coalesce(array_agg(s.synonym ORDER BY s.synonym)
                    FILTER (WHERE s.synonym IS NOT NULL), '{}') AS synonyms
    FROM interactions.contraindication c
    LEFT JOIN interactions.disease_synonym s
      ON c.disease_id <> '' AND s.disease_id = c.disease_id
    WHERE c.ingredient = ANY(:keys)
    GROUP BY c.ingredient, c.disease, c.disease_id, c.label_text, c.source
    """
)
_INSERT_SYNONYM = text(
    """
    INSERT INTO interactions.disease_synonym (disease_id, synonym, snapshot_id)
    VALUES (:disease_id, :synonym, :snapshot_id) ON CONFLICT DO NOTHING
    """
)


class PostgresContraindicationStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def replace_source(
        self,
        source: str,
        records: Sequence[ContraindicationRecord],
        *,
        source_ref: str,
        snapshot_id: str,
        fetched_at: datetime,
        trust: str,
    ) -> None:
        """Make the source's records exactly `records`, in one transaction."""
        async with self._session_factory() as session, session.begin():
            await session.execute(
                text("DELETE FROM interactions.contraindication WHERE source = :source"),
                {"source": source},
            )
            for start in range(0, len(records), _BATCH):
                await session.execute(
                    _UPSERT_CONTRAINDICATION,
                    [
                        {
                            "ingredient": r.ingredient,
                            "disease": r.disease,
                            "disease_id": r.disease_id,
                            "label_text": r.text,
                            "source": source,
                            "source_ref": source_ref,
                            "snapshot_id": snapshot_id,
                            "fetched_at": fetched_at,
                            "trust": trust,
                        }
                        for r in records[start : start + _BATCH]
                    ],
                )

    async def for_ingredients(self, keys: Collection[str]) -> list[ContraindicationRecord]:
        async with self._session_factory() as session:
            result = await session.execute(_CONTRAINDICATIONS, {"keys": list(keys)})
            return [
                ContraindicationRecord(
                    row.ingredient,
                    row.disease,
                    row.disease_id,
                    row.label_text,
                    row.source,
                    tuple(row.synonyms),
                )
                for row in result
            ]

    async def replace_synonyms(self, rows: Sequence[tuple[str, str]], *, snapshot_id: str) -> None:
        """Make the disease synonyms exactly `rows` (disease id, synonym), in one transaction."""
        async with self._session_factory() as session, session.begin():
            await session.execute(text("DELETE FROM interactions.disease_synonym"))
            for start in range(0, len(rows), _BATCH):
                await session.execute(
                    _INSERT_SYNONYM,
                    [
                        {"disease_id": term, "synonym": name, "snapshot_id": snapshot_id}
                        for term, name in rows[start : start + _BATCH]
                    ],
                )


_REJECTED = text(
    """
    SELECT label_key, other_key, quote_id FROM interactions.mention_verdict
    WHERE verdict = 'no' AND label_key = ANY(:labels) AND other_key = ANY(:others)
    """
)
_INSERT_VERDICT = text(
    """
    INSERT INTO interactions.mention_verdict (label_key, other_key, quote_id, verdict, model)
    VALUES (:label_key, :other_key, :quote_id, :verdict, :model) ON CONFLICT DO NOTHING
    """
)


class PostgresMentionVerdicts:
    """A language model's answers about label mentions (`MentionVerdicts`)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def rejected(
        self, mentions: Collection[tuple[str, str, str]]
    ) -> set[tuple[str, str, str]]:
        if not mentions:
            return set()
        labels = sorted({m[0] for m in mentions})
        others = sorted({m[1] for m in mentions})
        async with self._session_factory() as session:
            rows = await session.execute(_REJECTED, {"labels": labels, "others": others})
            found = {(row.label_key, row.other_key, row.quote_id) for row in rows}
        return found & set(mentions)

    async def replace(self, rows: Sequence[MentionVerdict], *, model: str) -> None:
        """Make the answers exactly `rows`, in one transaction."""
        async with self._session_factory() as session, session.begin():
            await session.execute(text("DELETE FROM interactions.mention_verdict"))
            for start in range(0, len(rows), _BATCH):
                await session.execute(
                    _INSERT_VERDICT,
                    [
                        {
                            "label_key": r.label_key,
                            "other_key": r.other_key,
                            "quote_id": r.quote_id,
                            "verdict": r.verdict,
                            "model": model,
                        }
                        for r in rows[start : start + _BATCH]
                    ],
                )
