"""Room on a database with a size limit, checked before a migration that needs much of it.

Neon's free plan holds 1,024 MB for all databases of a project (`neon.max_cluster_size`) and stops
any write past it. A migration that rewrites a table, or builds a large index, needs the new copy's
size free while the old one still stands: on 2026-12-06 one needed about 670 MB with 150 MB free
and failed after the backup and an hour's wait. A migration that needs room calls `require_room`
first, so it stops before writing anything, with the numbers. Without the setting (local Postgres)
there is no limit to check.
"""

from sqlalchemy import text
from sqlalchemy.engine import Connection

_MB = 1024 * 1024
_LIMIT = text("SELECT setting FROM pg_settings WHERE name = 'neon.max_cluster_size'")
_USED = text("SELECT sum(pg_database_size(datname)) FROM pg_database WHERE NOT datistemplate")


class NotEnoughRoom(RuntimeError):
    pass


def check_room(*, limit_mb: int | None, used_mb: int, needs_mb: int, what: str) -> None:
    if limit_mb is None:
        return
    free = limit_mb - used_mb
    if needs_mb > free:
        raise NotEnoughRoom(
            f"{what} needs {needs_mb} MB free and {free} MB are free "
            f"({used_mb} MB used of the {limit_mb} MB limit): make room first "
            "(scripts/db_size_report.py shows what takes it)"
        )


def require_room(connection: Connection, needs_mb: int, what: str) -> None:
    limit = connection.execute(_LIMIT).scalar()
    used = connection.execute(_USED).scalar() or 0
    check_room(
        limit_mb=int(limit) if limit is not None else None,
        used_mb=round(int(used) / _MB),
        needs_mb=needs_mb,
        what=what,
    )
