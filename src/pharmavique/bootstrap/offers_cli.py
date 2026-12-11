"""`pharmavique offers-crawl`, `offers-watchdog` and `offers-report`: load a pharmacy's drugs,
check every scheduled pharmacy was crawled, and look at what is stored.

The crawl writes to the database in PHARMAVIQUE_DATABASE_URL and refuses a database that is not on
this machine unless `--allow-remote` is given: a pharmacy catalog is large and Neon Free is small.
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import text

from pharmavique.bootstrap.settings import get_settings
from pharmavique.foundation.db.engine import create_engine, create_session_factory
from pharmavique.offers.application.crawl import CrawlBudget, InitialLoad, record_refusal
from pharmavique.offers.application.images import DownloadImages
from pharmavique.offers.application.ports import SourceBlocked
from pharmavique.offers.domain.health import Health, silent_retailers
from pharmavique.offers.domain.model import RunStatus
from pharmavique.offers.infrastructure.config import load_retailers
from pharmavique.offers.infrastructure.fetch import USER_AGENT, PoliteFetcher
from pharmavique.offers.infrastructure.images import DiskImageSink, PostgresImageStore
from pharmavique.offers.infrastructure.parsing import decode, parse_product
from pharmavique.offers.infrastructure.persistence import PostgresListingStore, last_run_starts
from pharmavique.offers.infrastructure.sitemap import SitemapReader

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_PARTIAL = 2
EXIT_STOPPED = 3
EXIT_NO_DATABASE = 4
EXIT_BAD_ARGUMENT = 5
EXIT_UNHEALTHY = 6  # the run finished but its health check failed (plan v4, 0.4)
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}


def add_arguments(commands: Any) -> None:
    crawl = commands.add_parser(
        "offers-crawl",
        help="load every product of one pharmacy from its sitemaps (resumable, polite)",
    )
    crawl.add_argument("--retailer", required=True)
    crawl.add_argument("--config-dir", default="config/retailers")
    crawl.add_argument("--limit", type=int, help="at most N pages in this run (for a trial)")
    crawl.add_argument("--max-minutes", type=float, help="stop starting pages after M minutes")
    crawl.add_argument(
        "--allow-remote", action="store_true", help="write to a database that is not local"
    )
    images = commands.add_parser(
        "offers-images",
        help="download the main picture of every listing of one pharmacy (resumable)",
    )
    images.add_argument("--retailer", required=True)
    images.add_argument("--config-dir", default="config/retailers")
    images.add_argument("--folder", default="data/offers/images")
    images.add_argument("--limit", type=int, help="at most N pictures in this run (for a trial)")
    images.add_argument("--allow-remote", action="store_true")
    watchdog = commands.add_parser(
        "offers-watchdog", help="fail when a scheduled pharmacy has no crawl run in the last hours"
    )
    watchdog.add_argument("--retailers", required=True, help="comma-separated retailer ids")
    watchdog.add_argument("--hours", type=float, default=26.0)
    report = commands.add_parser("offers-report", help="what the pharmacies' catalogs hold now")
    report.add_argument("--retailer")


def _is_local(url: str) -> bool:
    return (urlparse(url.replace("+asyncpg", "")).hostname or "") in LOCAL_HOSTS


async def crawl(args: argparse.Namespace) -> int:
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    if not args.allow_remote and not _is_local(secret.get_secret_value()):
        print(
            "the database is not on this machine; pass --allow-remote to write to it",
            file=sys.stderr,
        )
        return EXIT_BAD_ARGUMENT
    configs = load_retailers(Path(args.config_dir))
    config = configs.get(args.retailer)
    if config is None:
        print(
            f"no retailer {args.retailer!r}; known: {', '.join(sorted(configs))}", file=sys.stderr
        )
        return EXIT_BAD_ARGUMENT
    engine = create_engine(secret.get_secret_value())
    try:
        store = PostgresListingStore(create_session_factory(engine), config)
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True
        ) as client:
            try:
                fetcher = await PoliteFetcher.for_retailer(config, client)
            except SourceBlocked as exc:
                report = await record_refusal(store, datetime.now(UTC), str(exc))
                print(f"{config.name}: health {report.health.health.value}: {report.health.reason}")
                return EXIT_STOPPED
            try:
                use = InitialLoad(
                    SitemapReader(config, fetcher),
                    fetcher,
                    store,
                    lambda html, url: parse_product(html, url, config),
                    lambda: datetime.now(UTC),
                    decode,
                    drug_sections=config.drug_sections,
                )
                print(f"{config.name}: one request every {fetcher.interval:g} s", flush=True)
                report = await use.run(
                    CrawlBudget(
                        limit=args.limit,
                        max_seconds=None if args.max_minutes is None else args.max_minutes * 60,
                    )
                )
            except SourceBlocked as exc:
                print(f"stopped, the site refused: {exc}", file=sys.stderr)
                return EXIT_STOPPED
    finally:
        await engine.dispose()
    shown = dict(sorted(report.counters.items()))
    print(f"{config.name}: {report.status.value} {shown}")
    if report.message:
        print(f"{config.name}: stopped because {report.message}")
    verdict = report.health
    print(
        f"{config.name}: health {verdict.health.value}"
        + (f": {verdict.reason}" if verdict.reason else "")
    )
    if verdict.health in (Health.DEGRADED, Health.NO_DRUGS):
        return EXIT_UNHEALTHY
    return {
        RunStatus.COMPLETE: EXIT_OK,
        RunStatus.PARTIAL: EXIT_PARTIAL,
        RunStatus.BLOCKED: EXIT_STOPPED,
        RunStatus.FAILED: EXIT_FAILED,
    }[report.status]


async def watchdog(args: argparse.Namespace) -> int:
    """Plan v4, 0.4: a scheduled pharmacy with no run at all is an alarm of its own."""
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    wanted = [r.strip() for r in args.retailers.split(",") if r.strip()]
    engine = create_engine(secret.get_secret_value())
    try:
        last = await last_run_starts(create_session_factory(engine))
    finally:
        await engine.dispose()
    silent = silent_retailers(last, wanted, datetime.now(UTC), args.hours)
    for retailer in silent:
        seen = last.get(retailer)
        when = seen.isoformat(timespec="minutes") if seen else "never"
        print(f"{retailer}: no crawl run in the last {args.hours:g} hours (last: {when})")
    if silent:
        return EXIT_FAILED
    print(f"every scheduled pharmacy ran in the last {args.hours:g} hours: {', '.join(wanted)}")
    return EXIT_OK


async def images(args: argparse.Namespace) -> int:
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    if not args.allow_remote and not _is_local(secret.get_secret_value()):
        print(
            "the database is not on this machine; pass --allow-remote to write to it",
            file=sys.stderr,
        )
        return EXIT_BAD_ARGUMENT
    config = load_retailers(Path(args.config_dir)).get(args.retailer)
    if config is None:
        print(f"no retailer {args.retailer!r}", file=sys.stderr)
        return EXIT_BAD_ARGUMENT
    engine = create_engine(secret.get_secret_value())
    totals: dict[str, int] = {}
    try:
        store = PostgresImageStore(create_session_factory(engine), config.id)
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True
        ) as client:
            fetchers: dict[str, PoliteFetcher] = {}

            async def fetcher_for(host: str) -> PoliteFetcher:
                if host not in fetchers:
                    fetchers[host] = await PoliteFetcher.for_base(
                        f"https://{host}", config.min_interval, client
                    )
                return fetchers[host]

            use = DownloadImages(
                store, fetcher_for, DiskImageSink(Path(args.folder)), lambda: datetime.now(UTC)
            )
            budget = args.limit
            status = RunStatus.COMPLETE
            try:
                while budget is None or budget > 0:
                    batch = 500 if budget is None else min(500, budget)
                    done = await use.run(batch)
                    for key, value in done.counters.items():
                        if key != "remaining":
                            totals[key] = totals.get(key, 0) + value
                    if done.status is RunStatus.BLOCKED:
                        status = RunStatus.BLOCKED
                        print(f"stopped because {done.message}", file=sys.stderr)
                        break
                    if done.counters.get("remaining", 0) == 0:
                        break
                    if budget is not None:
                        budget -= batch
            except SourceBlocked as exc:
                print(f"stopped, the site refused: {exc}", file=sys.stderr)
                return EXIT_STOPPED
    finally:
        await engine.dispose()
    print(f"{config.name} pictures: {status.value} {dict(sorted(totals.items()))}")
    return EXIT_STOPPED if status is RunStatus.BLOCKED else EXIT_OK


async def report(args: argparse.Namespace) -> int:
    secret = get_settings().database_url
    if secret is None:
        print("set PHARMAVIQUE_DATABASE_URL (see .env.example)", file=sys.stderr)
        return EXIT_NO_DATABASE
    engine = create_engine(secret.get_secret_value())
    try:
        async with engine.connect() as connection:
            rows = await connection.execute(
                text(
                    """
                    SELECT l.retailer_id, count(*) AS listings,
                        count(*) FILTER (WHERE l.category = 'medicine') AS medicines,
                        count(*) FILTER (WHERE l.category = 'unclassified') AS unclassified,
                        count(*) FILTER (WHERE l.price_amount IS NOT NULL) AS with_price,
                        count(*) FILTER (WHERE cardinality(l.image_urls) > 0) AS with_image,
                        count(*) FILTER (WHERE l.barcode IS NOT NULL) AS with_barcode,
                        count(*) FILTER (WHERE t.listing_id IS NOT NULL) AS with_description,
                        count(*) FILTER (WHERE l.ingredients_text IS NOT NULL) AS with_ingredients
                    FROM offers.listing l LEFT JOIN offers.listing_text t ON t.listing_id = l.id
                    WHERE (CAST(:r AS text) IS NULL OR l.retailer_id = :r)
                    GROUP BY 1 ORDER BY 1
                    """
                ),
                {"r": args.retailer},
            )
            for row in rows:
                print(dict(row._mapping))
    finally:
        await engine.dispose()
    return EXIT_OK
