"""PostgreSQL store over `recognition.barcode_confirmations`, under row-level security.

Writes run as the person, so the policy limits them to that person's rows. Counting has to see
everyone's rows, so it sets `app.system`; it returns numbers only, never who confirmed what.
"""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_SET_USER = text("SELECT set_config('app.user_id', :user_id, true)")
_SET_SYSTEM = text("SELECT set_config('app.system', 'on', true)")


class PostgresBarcodeStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def counts(self, gtin: str) -> Mapping[str, int]:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_SYSTEM)
            rows = await session.execute(
                text(
                    "SELECT register_number, count(*) FROM recognition.barcode_confirmations "
                    "WHERE gtin = :g GROUP BY register_number"
                ),
                {"g": gtin},
            )
            return {register: int(people) for register, people in rows}

    async def confirm(self, user_id: UUID, gtin: str, register_number: str, at: datetime) -> None:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_USER, {"user_id": str(user_id)})
            await session.execute(
                text(
                    "INSERT INTO recognition.barcode_confirmations "
                    "(gtin, user_id, register_number, confirmed_at) VALUES (:g, :u, :r, :t) "
                    "ON CONFLICT (gtin, user_id) DO UPDATE SET "
                    "register_number = EXCLUDED.register_number, "
                    "confirmed_at = EXCLUDED.confirmed_at"
                ),
                {"g": gtin, "u": user_id, "r": register_number, "t": at},
            )

    async def forget(self, user_id: UUID) -> None:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_USER, {"user_id": str(user_id)})
            await session.execute(
                text("DELETE FROM recognition.barcode_confirmations WHERE user_id = :u"),
                {"u": user_id},
            )
