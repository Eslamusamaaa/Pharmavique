"""Alembic environment (async). Migrations are written by hand; there is no autogenerate."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

if not config.get_main_option("sqlalchemy.url"):
    from pharmavique.bootstrap.settings import Settings

    secret = Settings().database_url  # reads the environment and the git-ignored .env
    if secret is None:
        raise RuntimeError("set PHARMAVIQUE_DATABASE_URL in the environment or .env to migrate")
    config.set_main_option("sqlalchemy.url", secret.get_secret_value().replace("%", "%%"))

target_metadata = None


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _run(connection: Connection) -> None:
    # Each migration commits on its own: space a dropped index or table held comes back only at
    # commit, and a failure keeps the migrations before it (Neon's free plan holds 1,024 MB in
    # all; one transaction for every migration failed for want of room on 2026-12-06).
    context.configure(
        connection=connection, target_metadata=target_metadata, transaction_per_migration=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with engine.connect() as connection:
        await connection.run_sync(_run)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
