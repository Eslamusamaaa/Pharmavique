"""PostgreSQL store over the `watchlist` schema, under row-level security.

Every call runs in one transaction that first tells the database who is asking
(`app.user_id`), so the policies in the migration limit it to that person's rows even if a query
here forgot its own `WHERE user_id`. Event handlers that must see every holder of a medicine set
`app.system` instead; nothing reachable from an API request does.
"""

import json
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pharmavique.watchlist.application.reminders import MedicineDate
from pharmavique.watchlist.domain.family import Member, Person
from pharmavique.watchlist.domain.model import (
    Alert,
    AlertKind,
    Allergy,
    MedicineStatus,
    SavedMedicine,
    ShelfItem,
)
from pharmavique.watchlist.domain.reminders import DatedMedicine

_SET_USER = text("SELECT set_config('app.user_id', :user_id, true)")
_SET_SYSTEM = text("SELECT set_config('app.system', 'on', true)")


def _of(who: Person) -> dict[str, object]:
    return {"u": who.user_id, "m": who.member_id}


def _alert(row: Any) -> Alert:
    return Alert(
        id=row.id,
        user_id=row.user_id,
        kind=AlertKind(row.kind),
        register_number=row.register_number,
        event_id=row.event_id,
        occurred_at=row.occurred_at,
        details=row.details,
        created_at=row.created_at,
        read_at=row.read_at,
        member_id=row.member_id,
        member_label=row.label,
    )


class PostgresWatchlistStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    @asynccontextmanager
    async def _as_user(self, user_id: UUID) -> AsyncIterator[AsyncSession]:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_USER, {"user_id": str(user_id)})
            yield session

    @asynccontextmanager
    async def _as_system(self) -> AsyncIterator[AsyncSession]:
        async with self._session_factory() as session, session.begin():
            await session.execute(_SET_SYSTEM)
            yield session

    # ---- family members ----------------------------------------------------------------
    async def members(self, user_id: UUID) -> list[Member]:
        async with self._as_user(user_id) as session:
            rows = await session.execute(
                text(
                    "SELECT id, label, added_at FROM watchlist.members "
                    "WHERE user_id = :u ORDER BY added_at, id"
                ),
                {"u": user_id},
            )
            return [Member(r.id, r.label, r.added_at) for r in rows]

    async def add_member(self, user_id: UUID, member: Member) -> None:
        async with self._as_user(user_id) as session:
            await session.execute(
                text(
                    "INSERT INTO watchlist.members (user_id, id, label, added_at) "
                    "VALUES (:u, :i, :l, :t)"
                ),
                {"u": user_id, "i": member.id, "l": member.label, "t": member.added_at},
            )

    async def rename_member(self, user_id: UUID, member_id: UUID, label: str) -> None:
        async with self._as_user(user_id) as session:
            await session.execute(
                text("UPDATE watchlist.members SET label = :l WHERE user_id = :u AND id = :i"),
                {"u": user_id, "i": member_id, "l": label},
            )

    async def remove_member(self, user_id: UUID, member_id: UUID) -> bool:
        async with self._as_user(user_id) as session:
            result = await session.execute(
                text("DELETE FROM watchlist.members WHERE user_id = :u AND id = :i RETURNING id"),
                {"u": user_id, "i": member_id},
            )
            return result.first() is not None

    # ---- saved medicines ---------------------------------------------------------------
    async def add_medicine(self, who: Person, medicine: SavedMedicine) -> bool:
        async with self._as_user(who.user_id) as session:
            result = await session.execute(
                text(
                    "INSERT INTO watchlist.saved_medicines "
                    "(user_id, member_id, register_number, added_at) VALUES (:u, :m, :r, :t) "
                    "ON CONFLICT (user_id, member_id, register_number) DO UPDATE "
                    "SET status = 'current', status_changed_at = EXCLUDED.added_at "
                    "WHERE watchlist.saved_medicines.status = 'past' "
                    "RETURNING register_number"
                ),
                {**_of(who), "r": medicine.register_number, "t": medicine.added_at},
            )
            return result.first() is not None

    async def remove_medicine(self, who: Person, register_number: str) -> bool:
        async with self._as_user(who.user_id) as session:
            result = await session.execute(
                text(
                    "DELETE FROM watchlist.saved_medicines "
                    "WHERE user_id = :u AND member_id IS NOT DISTINCT FROM :m "
                    "AND register_number = :r RETURNING register_number"
                ),
                {**_of(who), "r": register_number},
            )
            return result.first() is not None

    async def medicines(self, who: Person) -> list[SavedMedicine]:
        async with self._as_user(who.user_id) as session:
            rows = await session.execute(
                text(
                    "SELECT register_number, added_at, status, status_changed_at, expires_on, "
                    "buy_again_on "
                    "FROM watchlist.saved_medicines "
                    "WHERE user_id = :u AND member_id IS NOT DISTINCT FROM :m "
                    "ORDER BY added_at DESC, register_number"
                ),
                _of(who),
            )
            return [
                SavedMedicine(
                    r.register_number,
                    r.added_at,
                    MedicineStatus(r.status),
                    r.status_changed_at,
                    r.expires_on,
                    r.buy_again_on,
                )
                for r in rows
            ]

    async def set_medicine_status(
        self, who: Person, register_number: str, status: MedicineStatus, at: datetime
    ) -> bool:
        async with self._as_user(who.user_id) as session:
            result = await session.execute(
                text(
                    "UPDATE watchlist.saved_medicines SET status = :s, status_changed_at = :t "
                    "WHERE user_id = :u AND member_id IS NOT DISTINCT FROM :m "
                    "AND register_number = :r RETURNING register_number"
                ),
                {**_of(who), "r": register_number, "s": status.value, "t": at},
            )
            return result.first() is not None

    # ---- dates -------------------------------------------------------------------------
    async def set_dates(
        self,
        who: Person,
        register_number: str,
        dates: Mapping[MedicineDate, date | None],
        at: datetime,
    ) -> bool:
        changes = ", ".join(
            f"{d.value} = :{d.value}, {d.value}_set_at = CASE "
            f"WHEN {d.value} IS DISTINCT FROM :{d.value} THEN :t ELSE {d.value}_set_at END"
            for d in dates
        )
        async with self._as_user(who.user_id) as session:
            result = await session.execute(
                text(
                    f"UPDATE watchlist.saved_medicines SET {changes or 'status = status'} "  # noqa: S608
                    "WHERE user_id = :u AND member_id IS NOT DISTINCT FROM :m "
                    "AND register_number = :r RETURNING register_number"
                ),
                {
                    **_of(who),
                    "r": register_number,
                    **({"t": at} if dates else {}),
                    **{d.value: value for d, value in dates.items()},
                },
            )
            return result.first() is not None

    async def dated_medicines(self, first: date, last: date) -> list[DatedMedicine]:
        async with self._as_system() as session:
            rows = await session.execute(
                text(
                    "SELECT user_id, member_id, register_number, d.kind, d.day, d.set_at "
                    "FROM watchlist.saved_medicines, LATERAL (VALUES "
                    "('expiry_soon', expires_on, expires_on_set_at), "
                    "('buy_again_soon', buy_again_on, buy_again_on_set_at)) "
                    "AS d(kind, day, set_at) "
                    "WHERE status = 'current' AND d.day BETWEEN :first AND :last "
                    "ORDER BY d.day, user_id, member_id, register_number"
                ),
                {"first": first, "last": last},
            )
            return [
                DatedMedicine(
                    Person(r.user_id, r.member_id),
                    r.register_number,
                    AlertKind(r.kind),
                    r.day,
                    r.set_at,
                )
                for r in rows
            ]

    # ---- shelf -------------------------------------------------------------------------
    async def add_shelf_items(
        self, user_id: UUID, register_numbers: Iterable[str], at: datetime
    ) -> int:
        added = 0
        async with self._as_user(user_id) as session:
            for register_number in register_numbers:
                result = await session.execute(
                    text(
                        "INSERT INTO watchlist.shelf_items (user_id, register_number, added_at) "
                        "VALUES (:u, :r, :t) ON CONFLICT DO NOTHING RETURNING register_number"
                    ),
                    {"u": user_id, "r": register_number, "t": at},
                )
                added += 1 if result.first() is not None else 0
        return added

    async def remove_shelf_item(self, user_id: UUID, register_number: str) -> bool:
        async with self._as_user(user_id) as session:
            result = await session.execute(
                text(
                    "DELETE FROM watchlist.shelf_items "
                    "WHERE user_id = :u AND register_number = :r RETURNING register_number"
                ),
                {"u": user_id, "r": register_number},
            )
            return result.first() is not None

    async def shelf(self, user_id: UUID) -> list[ShelfItem]:
        async with self._as_user(user_id) as session:
            rows = await session.execute(
                text(
                    "SELECT register_number, added_at FROM watchlist.shelf_items "
                    "WHERE user_id = :u ORDER BY added_at DESC, register_number"
                ),
                {"u": user_id},
            )
            return [ShelfItem(r.register_number, r.added_at) for r in rows]

    # ---- allergies ---------------------------------------------------------------------
    async def add_allergy(self, who: Person, allergy: Allergy) -> bool:
        async with self._as_user(who.user_id) as session:
            result = await session.execute(
                text(
                    "INSERT INTO watchlist.allergies "
                    "(user_id, member_id, key, ingredient, added_at) "
                    "VALUES (:u, :m, :k, :i, :t) ON CONFLICT DO NOTHING RETURNING key"
                ),
                {**_of(who), "k": allergy.key, "i": allergy.ingredient, "t": allergy.added_at},
            )
            return result.first() is not None

    async def remove_allergy(self, who: Person, key: str) -> bool:
        async with self._as_user(who.user_id) as session:
            result = await session.execute(
                text(
                    "DELETE FROM watchlist.allergies "
                    "WHERE user_id = :u AND member_id IS NOT DISTINCT FROM :m "
                    "AND key = :k RETURNING key"
                ),
                {**_of(who), "k": key},
            )
            return result.first() is not None

    async def allergies(self, who: Person) -> list[Allergy]:
        async with self._as_user(who.user_id) as session:
            rows = await session.execute(
                text(
                    "SELECT ingredient, key, added_at FROM watchlist.allergies "
                    "WHERE user_id = :u AND member_id IS NOT DISTINCT FROM :m "
                    "ORDER BY added_at, key"
                ),
                _of(who),
            )
            return [Allergy(r.ingredient, r.key, r.added_at) for r in rows]

    # ---- alerts ------------------------------------------------------------------------
    async def holders_of(self, register_number: str) -> list[Person]:
        async with self._as_system() as session:
            rows = await session.execute(
                text(
                    "SELECT user_id, member_id FROM watchlist.saved_medicines "
                    "WHERE register_number = :r AND status = 'current' "
                    "UNION SELECT user_id, NULL FROM watchlist.shelf_items "
                    "WHERE register_number = :r"
                ),
                {"r": register_number},
            )
            return [Person(r.user_id, r.member_id) for r in rows]

    async def add_alert(self, alert: Alert) -> bool:
        async with self._as_user(alert.user_id) as session:
            result = await session.execute(
                text(
                    "INSERT INTO watchlist.alerts (id, user_id, member_id, kind, register_number, "
                    "event_id, occurred_at, details, created_at) "
                    "VALUES (:id, :u, :m, :k, :r, :e, :o, CAST(:d AS jsonb), :c) "
                    "ON CONFLICT (user_id, member_id, event_id) DO NOTHING RETURNING id"
                ),
                {
                    "id": alert.id,
                    "u": alert.user_id,
                    "m": alert.member_id,
                    "k": alert.kind.value,
                    "r": alert.register_number,
                    "e": alert.event_id,
                    "o": alert.occurred_at,
                    "d": json.dumps(dict(alert.details)),
                    "c": alert.created_at,
                },
            )
            return result.first() is not None

    async def alerts(self, user_id: UUID, unread_only: bool, limit: int) -> list[Alert]:
        async with self._as_user(user_id) as session:
            rows = await session.execute(
                text(
                    "SELECT a.*, m.label FROM watchlist.alerts a LEFT JOIN watchlist.members m "
                    "ON m.user_id = a.user_id AND m.id = a.member_id "
                    "WHERE a.user_id = :u AND (NOT :unread OR a.read_at IS NULL) "
                    "ORDER BY a.occurred_at DESC, a.id LIMIT :n"
                ),
                {"u": user_id, "unread": unread_only, "n": limit},
            )
            return [_alert(r) for r in rows]

    async def pending_email_alerts(self, limit: int) -> list[Alert]:
        async with self._as_system() as session:
            rows = await session.execute(
                text(
                    "SELECT a.*, m.label FROM watchlist.alerts a LEFT JOIN watchlist.members m "
                    "ON m.user_id = a.user_id AND m.id = a.member_id "
                    "WHERE a.emailed_at IS NULL AND a.read_at IS NULL "
                    "ORDER BY a.created_at, a.id LIMIT :n"
                ),
                {"n": limit},
            )
            return [_alert(r) for r in rows]

    async def mark_emailed(self, alert_ids: Iterable[UUID], at: datetime) -> None:
        ids = list(alert_ids)
        if not ids:
            return
        async with self._as_system() as session:
            await session.execute(
                text("UPDATE watchlist.alerts SET emailed_at = :t WHERE id = ANY(:ids)"),
                {"t": at, "ids": ids},
            )

    async def unread_count(self, user_id: UUID) -> int:
        async with self._as_user(user_id) as session:
            result = await session.execute(
                text(
                    "SELECT count(*) FROM watchlist.alerts WHERE user_id = :u AND read_at IS NULL"
                ),
                {"u": user_id},
            )
            return int(result.scalar_one())

    async def mark_read(self, user_id: UUID, alert_id: UUID | None) -> int:
        async with self._as_user(user_id) as session:
            result = await session.execute(
                text(
                    "UPDATE watchlist.alerts SET read_at = now() "
                    "WHERE user_id = :u AND read_at IS NULL "
                    "AND (CAST(:a AS uuid) IS NULL OR id = :a) "
                    "RETURNING id"
                ),
                {"u": user_id, "a": alert_id},
            )
            return len(result.all())

    async def forget(self, user_id: UUID) -> None:
        async with self._as_user(user_id) as session:
            for table in ("saved_medicines", "allergies", "alerts", "shelf_items", "members"):
                await session.execute(
                    text(f"DELETE FROM watchlist.{table} WHERE user_id = :u"),  # noqa: S608
                    {"u": user_id},
                )
