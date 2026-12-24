"""Barcode confirmations against a real Postgres, as an ordinary role so row-level security applies.

The development database user is a superuser, and superusers skip row-level security; see
test_watchlist_postgres.py.
"""

import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.recognition.infrastructure.barcodes_postgres import PostgresBarcodeStore

pytestmark = pytest.mark.integration

ROLE = "pv_rls_test_barcodes"
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
GTIN, OTHER = "06281234567895", "04006381333931"


@pytest.fixture
async def limited(
    migrated_url: URL, engine: AsyncEngine
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    password = secrets.token_hex(16)
    async with engine.begin() as connection:
        # before the grants: see the same line in test_watchlist_postgres.py
        await connection.execute(text("TRUNCATE recognition.barcode_confirmations"))
        there = await connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": ROLE}
        )
        if there.first():
            await connection.execute(text(f"DROP OWNED BY {ROLE}"))
        await connection.execute(text(f"DROP ROLE IF EXISTS {ROLE}"))
        await connection.execute(
            text(f"CREATE ROLE {ROLE} LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '{password}'")
        )
        await connection.execute(text(f"GRANT USAGE ON SCHEMA recognition TO {ROLE}"))
        await connection.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA recognition "
                f"TO {ROLE}"
            )
        )
    url = migrated_url.set(username=ROLE, password=password)
    limited_engine = create_engine(url.render_as_string(hide_password=False))
    yield create_session_factory(limited_engine)
    await limited_engine.dispose()


async def test_people_are_counted_once_each_and_can_change_their_choice(
    limited: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresBarcodeStore(limited)
    first, second = uuid4(), uuid4()
    await store.confirm(first, GTIN, "1-1", NOW)
    await store.confirm(first, GTIN, "1-1", NOW)
    await store.confirm(second, GTIN, "2-2", NOW)
    await store.confirm(second, OTHER, "3-3", NOW)
    before = dict(await store.counts(GTIN))

    await store.confirm(second, GTIN, "1-1", NOW)

    assert before == {"1-1": 1, "2-2": 1}
    assert dict(await store.counts(GTIN)) == {"1-1": 2}


async def test_forgetting_a_person_leaves_the_others(
    limited: async_sessionmaker[AsyncSession],
) -> None:
    store = PostgresBarcodeStore(limited)
    first, second = uuid4(), uuid4()
    for person in (first, second):
        await store.confirm(person, GTIN, "1-1", NOW)

    await store.forget(first)

    assert dict(await store.counts(GTIN)) == {"1-1": 1}


async def test_nobody_reads_or_writes_another_persons_rows(
    limited: async_sessionmaker[AsyncSession],
) -> None:
    await PostgresBarcodeStore(limited).confirm(uuid4(), GTIN, "1-1", NOW)
    count = text("SELECT count(*) FROM recognition.barcode_confirmations")
    insert = text(
        "INSERT INTO recognition.barcode_confirmations VALUES (:g, :someone_else, '2-2', now())"
    )
    be = text("SELECT set_config('app.user_id', :me, true)")

    async with limited() as session, session.begin():
        nobody = (await session.execute(count)).scalar_one()
        await session.execute(be, {"me": str(uuid4())})
        stranger = (await session.execute(count)).scalar_one()
        with pytest.raises(DBAPIError):
            await session.execute(insert, {"g": GTIN, "someone_else": uuid4()})

    assert (nobody, stranger) == (0, 0)
