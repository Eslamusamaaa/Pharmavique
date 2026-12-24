"""PostgreSQL store over `recognition.corrections` and `correction_consents`, under row-level
security. Counting sees everyone's rows (`app.system`) and returns numbers only, never who.
"""

from collections import defaultdict
from collections.abc import AsyncIterator, Collection, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.recognition.domain.corrections import Correction

_SET_USER = text("SELECT set_config('app.user_id', :user_id, true)")
_SET_SYSTEM = text("SELECT set_config('app.system', 'on', true)")


class PostgresCorrectionStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def _as_user(self, user_id: UUID) -> AsyncIterator[AsyncSession]:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_USER, {"user_id": str(user_id)})
            yield session

    async def agreed(self, user_id: UUID) -> bool | None:
        async with self._as_user(user_id) as session:
            answer: bool | None = await session.scalar(
                text("SELECT agreed FROM recognition.correction_consents WHERE user_id = :u"),
                {"u": user_id},
            )
            return answer

    async def answer(self, user_id: UUID, agreed: bool, at: datetime) -> None:
        async with self._as_user(user_id) as session:
            await session.execute(
                text(
                    "INSERT INTO recognition.correction_consents (user_id, agreed, answered_at) "
                    "VALUES (:u, :a, :t) ON CONFLICT (user_id) DO UPDATE "
                    "SET agreed = EXCLUDED.agreed, answered_at = EXCLUDED.answered_at"
                ),
                {"u": user_id, "a": agreed, "t": at},
            )
            if not agreed:
                await session.execute(
                    text("DELETE FROM recognition.corrections WHERE user_id = :u"), {"u": user_id}
                )

    async def keep(self, user_id: UUID, found: Correction, at: datetime) -> bool:
        async with self._as_user(user_id) as session:
            kept = await session.execute(
                text(
                    "INSERT INTO recognition.corrections (word, user_id, brand, corrected_at) "
                    "SELECT :w, :u, :b, :t FROM recognition.correction_consents "
                    "WHERE user_id = :u AND agreed "
                    "ON CONFLICT (word, user_id) DO UPDATE "
                    "SET brand = EXCLUDED.brand, corrected_at = EXCLUDED.corrected_at "
                    "RETURNING word"
                ),
                {"w": found.word, "u": user_id, "b": found.brand, "t": at},
            )
            return kept.first() is not None

    async def mine(self, user_id: UUID, words: Collection[str]) -> Mapping[str, str]:
        async with self._as_user(user_id) as session:
            rows = await session.execute(
                text(
                    "SELECT word, brand FROM recognition.corrections "
                    "WHERE user_id = :u AND word = ANY(:w)"
                ),
                {"u": user_id, "w": list(words)},
            )
            return {row.word: row.brand for row in rows}

    async def people(self, words: Collection[str]) -> Mapping[str, Mapping[str, int]]:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_SYSTEM)
            rows = await session.execute(
                text(
                    "SELECT word, brand, count(*) FROM recognition.corrections "
                    "WHERE word = ANY(:w) GROUP BY word, brand"
                ),
                {"w": list(words)},
            )
            found: dict[str, dict[str, int]] = defaultdict(dict)
            for word, brand, number in rows:
                found[word][brand] = int(number)
            return found

    async def forget(self, user_id: UUID) -> None:
        async with self._as_user(user_id) as session:
            for table in ("corrections", "correction_consents"):
                await session.execute(
                    text(f"DELETE FROM recognition.{table} WHERE user_id = :u"),  # noqa: S608
                    {"u": user_id},
                )
