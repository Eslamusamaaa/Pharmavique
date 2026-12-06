"""The knowledge chunk store against the real Postgres (pgvector schema from knowledge_0001)."""

from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.knowledge.domain.chunks import SourceDocument, chunk_document
from pharmavique.knowledge.infrastructure.postgres import (
    PostgresChunkStore,
    PostgresPassageSearch,
)

pytestmark = pytest.mark.integration


def doc(row_key: str, body: str, list_name: str = "dhpc") -> SourceDocument:
    return SourceDocument(
        list_name=list_name,
        row_key=row_key,
        title=f"title {row_key}",
        text=body,
        source_ref=f"https://www.sfda.gov.sa/{row_key}",
        snapshot_id="lists-1",
        fetched_at="2026-11-18T10:00:00+00:00",
        trust="official",
        ocr=row_key.startswith("ocr"),
        published="2021-01-10",
    )


@pytest.fixture
async def factory(migrated_url: URL) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(migrated_url.render_as_string(hide_password=False))
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE knowledge.chunk, knowledge.chunk_search"))
    yield create_session_factory(engine)
    await engine.dispose()


async def rows(factory: async_sessionmaker[AsyncSession]) -> list[tuple[str, str, bool, str]]:
    async with factory() as session:
        result = await session.execute(
            text("SELECT list_name, row_key, ocr, text FROM knowledge.chunk ORDER BY row_key")
        )
        return [(row[0], row[1], row[2], row[3]) for row in result]


async def test_replacing_a_list_stores_its_chunks_and_drops_what_is_gone(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresChunkStore(factory)
    first = chunk_document(doc("a#1", "Letter one.")) + chunk_document(doc("ocr#2", "Scanned."))
    await store.replace("dhpc", first)
    other = chunk_document(doc("r#1", "A recall.", list_name="drugs-circulars"))
    await store.replace("drugs-circulars", other)

    assert await rows(factory) == [
        ("dhpc", "a#1", False, "Letter one."),
        ("dhpc", "ocr#2", True, "Scanned."),
        ("drugs-circulars", "r#1", False, "A recall."),
    ]

    await store.replace("dhpc", chunk_document(doc("a#1", "Letter one.")))

    assert [row[1] for row in await rows(factory)] == ["a#1", "r#1"]  # other lists untouched


async def test_an_unchanged_chunk_keeps_its_vector_when_the_list_is_rebuilt(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresChunkStore(factory)
    chunks = chunk_document(doc("a#1", "Letter one."))
    await store.replace("dhpc", chunks)
    async with factory() as session, session.begin():
        await session.execute(
            text(
                "UPDATE knowledge.chunk SET embedding = array_fill(0.5, ARRAY[1024])::halfvec, "
                "embedding_model = 'fake' WHERE chunk_id = :id"
            ),
            {"id": chunks[0].chunk_id},
        )

    await store.replace("dhpc", chunks)

    async with factory() as session:
        model = await session.scalar(text("SELECT embedding_model FROM knowledge.chunk"))
    assert model == "fake"


async def test_adding_keeps_every_chunk_already_stored_and_lists_the_row_keys(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresChunkStore(factory)
    await store.replace("dhpc", chunk_document(doc("a#1", "Letter one.")))
    await store.replace(
        "drugs-circulars", chunk_document(doc("r#1", "A recall.", "drugs-circulars"))
    )

    await store.add("dhpc", chunk_document(doc("n#9", "A new letter.")))

    assert await rows(factory) == [
        ("dhpc", "a#1", False, "Letter one."),
        ("dhpc", "n#9", False, "A new letter."),
        ("drugs-circulars", "r#1", False, "A recall."),
    ]
    assert await store.row_keys("dhpc") == {"a#1", "n#9"}
    assert await store.row_keys("rmm") == set()


async def test_the_chunk_vectors_have_an_hnsw_cosine_index(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    async with factory() as session:
        result = await session.execute(
            text("SELECT indexdef FROM pg_indexes WHERE schemaname = 'knowledge'")
        )
        definitions = [row[0] for row in result]

    assert any("hnsw" in d and "halfvec_cosine_ops" in d for d in definitions)


_FILL = text(
    """
    INSERT INTO knowledge.chunk (chunk_id, list_name, row_key, position, title, text,
                                 source_ref, snapshot_id, trust, embedding, embedding_model)
    SELECT 'c' || i, 'dhpc', 'r' || i, 0, 't', 'x', 'https://www.sfda.gov.sa/', 'lists-1',
           'official',
           CASE WHEN i <= 3
                THEN (SELECT array_agg(CASE WHEN j % 2 = 0 THEN 1 ELSE -1 END)
                      FROM generate_series(1, 1024) j)::halfvec
                ELSE (SELECT array_agg(((i * 7 + j * 13) % 97) + 1)
                      FROM generate_series(1, 1024) j)::halfvec END,
           CASE WHEN i <= 3 THEN 'wanted' ELSE 'other' END
    FROM generate_series(1, 1000) i
    """
)


async def test_a_vector_search_through_the_index_still_finds_every_chunk_of_the_model(
    factory: async_sessionmaker[AsyncSession], migrated_url: URL
) -> None:
    # The three chunks of the asked model are the farthest from the query: an HNSW scan that
    # stops at its first candidates would filter them all away.
    async with factory() as session, session.begin():
        await session.execute(_FILL)
    engine = create_async_engine(
        migrated_url.render_as_string(hide_password=False),
        connect_args={"server_settings": {"enable_seqscan": "off"}},
    )
    try:
        search = PostgresPassageSearch(create_session_factory(engine))
        found = await search.by_vector("wanted", [1.0] * 1024, [], limit=5)
    finally:
        await engine.dispose()

    assert sorted(p.chunk_id for p in found) == ["c1", "c2", "c3"]


async def test_text_search_ranks_passages_by_how_many_question_words_they_hold(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # evaluation 2026-12-03, root cause C: trigram similarity of a whole question with a
    # 1,200-character chunk found the right passage for 20% of English questions
    store = PostgresChunkStore(factory)
    await store.replace(
        "dhpc",
        chunk_document(
            doc("a", "Premedicate patients with corticosteroids. Infusion reactions may occur.")
        )
        + chunk_document(doc("b", "Infusion of the drug is given over four hours."))
        + chunk_document(doc("c", "Hepatic impairment requires a dose adjustment.")),
    )

    found = await PostgresPassageSearch(factory).by_text(
        "What should patients do when an infusion reaction occurs after the drug?", [], 5
    )

    assert [p.chunk_id for p in found][:2] == [
        chunk_document(
            doc("a", "Premedicate patients with corticosteroids. Infusion reactions may occur.")
        )[0].chunk_id,
        chunk_document(doc("b", "Infusion of the drug is given over four hours."))[0].chunk_id,
    ]
    assert len(found) == 2  # a passage with none of the words is not returned


async def test_text_search_uses_an_index(factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session:
        result = await session.execute(
            text("SELECT indexdef FROM pg_indexes WHERE schemaname = 'knowledge'")
        )
        definitions = [row[0] for row in result]

    assert any("gin" in d.lower() and "search" in d for d in definitions)


async def test_the_search_words_follow_the_chunks_when_they_are_added_retitled_and_dropped(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # the words live in knowledge.chunk_search, kept in step by a trigger (knowledge_0004)
    store = PostgresChunkStore(factory)
    search = PostgresPassageSearch(factory)
    first = chunk_document(doc("a", "Rasagiline is a MAO-B inhibitor.", "us-labels"))
    await store.replace("us-labels", first)
    assert [p.row_key for p in await search.by_name("rasagiline", 5)] == ["a"]

    retitled = [replace(c, title="AZILECT label") for c in first]
    await store.replace("us-labels", retitled)
    assert [p.row_key for p in await search.by_name("azilect", 5)] == ["a"]

    await store.replace("us-labels", [])
    assert await search.by_name("rasagiline", 5) == []
    async with factory() as session:
        left = await session.execute(text("SELECT count(*) FROM knowledge.chunk_search"))
        assert left.scalar_one() == 0


async def test_a_name_search_finds_the_passages_that_name_it_as_a_whole(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # evaluation 2026-12-03, root cause C: a brand not registered here (AZILECT) is named in the
    # US label of its ingredient, which the assistant never searched
    store = PostgresChunkStore(factory)
    await store.replace(
        "us-labels",
        chunk_document(doc("a", "AZILECT (rasagiline) is indicated for Parkinson's.", "us-labels"))
        + chunk_document(doc("b", "Rasagiline is a MAO-B inhibitor.", "us-labels"))
        + chunk_document(doc("c", "Plan the dose; B vitamins are not affected.", "us-labels"))
        + chunk_document(doc("d", "Take Plan B as soon as possible.", "us-labels")),
    )
    search = PostgresPassageSearch(factory)

    assert [p.text[:7] for p in await search.by_name("Azilect", 5)] == ["AZILECT"]
    assert [p.text for p in await search.by_name("plan b", 5)] == [
        "Take Plan B as soon as possible."
    ]
    assert await search.by_name("   ", 5) == []


async def test_a_rare_word_like_a_drug_name_counts_more_than_common_ones(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    # evaluation 2026-12-06: "patient" is in 68% of the chunks and "Glypressin" in 2, yet each
    # counted as much, so "What are the risks associated with Glypressin?" found risk passages
    store = PostgresChunkStore(factory)
    common = [
        doc(
            f"c{n}", "Patients at risk: the risks associated with the drug are listed.", "us-labels"
        )
        for n in range(4)
    ]
    rare = doc("g", "Glypressin: respiratory failure and sepsis.", "rmm")
    await store.replace("us-labels", [c for d in common for c in chunk_document(d)])
    await store.replace("rmm", chunk_document(rare))

    found = await PostgresPassageSearch(factory).by_text(
        "What are the risks associated with Glypressin?", [], 5
    )

    assert found[0].text == "Glypressin: respiratory failure and sepsis."
