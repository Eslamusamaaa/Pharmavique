"""`pharmavique reminders`: make the alerts for expiry and buy-again dates that are near.

It only fills the in-app inbox; `notify-emails`, run after it, emails them with the other alerts.
Running it again makes nothing twice.
"""

import argparse
import sys
from typing import Any

from pharmavique.bootstrap.features import get_features
from pharmavique.bootstrap.settings import get_settings
from pharmavique.foundation.clock import SystemClock
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.watchlist.application.reminders import ReminderService
from pharmavique.watchlist.infrastructure.postgres import PostgresWatchlistStore

EXIT_OK = 0
EXIT_NOT_CONFIGURED = 4


def add_arguments(commands: Any) -> None:
    commands.add_parser(
        "reminders", help="make the alerts for expiry and buy-again dates that are near"
    )


async def run(args: argparse.Namespace) -> int:
    if not get_features().reminders:
        print("reminders are switched off")
        return EXIT_OK
    settings = get_settings()
    if settings.database_url is None:
        print("set PHARMAVIQUE_DATABASE_URL first", file=sys.stderr)
        return EXIT_NOT_CONFIGURED
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        store = PostgresWatchlistStore(create_session_factory(engine))
        made = await ReminderService(store, SystemClock()).remind()
    finally:
        await engine.dispose()
    print(f"made {made} reminders")
    return EXIT_OK
