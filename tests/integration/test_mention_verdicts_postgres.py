"""The label mention answers against the real Postgres (table from interactions_0004)."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.interactions.domain.records import MentionVerdict
from pharmavique.interactions.infrastructure.postgres import PostgresMentionVerdicts

pytestmark = pytest.mark.integration


@pytest.fixture
async def factory(migrated_url: URL) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_engine(migrated_url.render_as_string(hide_password=False))
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE interactions.mention_verdict"))
    yield create_session_factory(engine)
    await engine.dispose()


async def test_only_sentences_judged_no_are_rejected(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresMentionVerdicts(factory)
    await store.replace(
        [
            MentionVerdict("ponesimod", "glatiramer", "q1", "no"),
            MentionVerdict("dabigatran", "rifampin", "q2", "yes"),
            MentionVerdict("lanadelumab", "heparin", "q3", "unclear"),
        ],
        model="groq m",
    )

    rejected = await store.rejected(
        {
            ("ponesimod", "glatiramer", "q1"),
            ("ponesimod", "glatiramer", "other sentence"),
            ("dabigatran", "rifampin", "q2"),
            ("lanadelumab", "heparin", "q3"),
        }
    )

    assert rejected == {("ponesimod", "glatiramer", "q1")}
    assert await store.rejected(set()) == set()


async def test_loading_again_replaces_every_answer(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresMentionVerdicts(factory)
    await store.replace([MentionVerdict("a", "b", "q", "no")], model="m")
    await store.replace([MentionVerdict("c", "d", "q", "no")], model="m")

    assert await store.rejected({("a", "b", "q"), ("c", "d", "q")}) == {("c", "d", "q")}
