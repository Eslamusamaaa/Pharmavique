"""Read-only report of how much room the database uses: per database, per schema, the largest
tables and indexes, and the limit Neon sets (nothing is written; only sizes and counts are printed,
so the output is safe in a public workflow log). Past `WARN_AT` of the limit it prints a GitHub
warning, so a full database is seen days before a write fails (2026-12-06: 874 of 1,024 MB used
when a migration failed for want of room).

PHARMAVIQUE_DATABASE_URL=... uv run python scripts/db_size_report.py
"""

import asyncio

from sqlalchemy import text

from pharmavique.bootstrap.settings import get_settings
from pharmavique.foundation.db.engine import create_engine

MB = 1024 * 1024
WARN_AT = 0.8

DATABASES = "SELECT datname, pg_database_size(datname) FROM pg_database WHERE NOT datistemplate"
SCHEMAS = """
SELECT n.nspname, sum(pg_total_relation_size(c.oid))
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'm') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
GROUP BY 1 ORDER BY 2 DESC
"""
RELATIONS = """
SELECT n.nspname || '.' || c.relname, c.relkind::text, pg_relation_size(c.oid),
       pg_total_relation_size(c.oid), c.reltuples::bigint
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'm', 'i') AND n.nspname NOT IN ('pg_catalog', 'information_schema')
ORDER BY pg_total_relation_size(c.oid) DESC LIMIT 30
"""
LIMIT = "SELECT setting FROM pg_settings WHERE name = 'neon.max_cluster_size'"
# halfvec and its HNSW index need pgvector 0.7 or later (knowledge_0007)
EXTENSIONS = "SELECT extname, extversion FROM pg_extension ORDER BY extname"


async def main() -> None:
    secret = get_settings().database_url
    assert secret is not None  # noqa: S101
    engine = create_engine(secret.get_secret_value())
    async with engine.connect() as conn:
        limit = (await conn.execute(text(LIMIT))).scalar()
        databases = list(await conn.execute(text(DATABASES)))
        used = sum(size for _, size in databases) / MB
        if limit is None:
            print(f"used: {used:.0f} MB (no size limit is set)")
        else:
            share, free = used / int(limit), int(limit) - used
            print(f"used: {used:.0f} MB of {limit} MB ({share:.0%}), free {free:.0f} MB")
            if share > WARN_AT:
                print(f"::warning::the database uses {share:.0%} of its {limit} MB limit")
        versions = ", ".join(f"{n} {v}" for n, v in await conn.execute(text(EXTENSIONS)))
        print(f"extensions: {versions}")
        for name, size in databases:
            print(f"database {name}: {size / MB:.0f} MB")
        for name, size in await conn.execute(text(SCHEMAS)):
            print(f"schema {name}: {size / MB:.0f} MB")
        print("largest relations (kind r=table m=view i=index): own MB, with indexes MB, rows")
        for name, kind, own, total, rows in await conn.execute(text(RELATIONS)):
            print(f"  {kind} {name}: {own / MB:.0f} / {total / MB:.0f} MB, {rows} rows")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
