"""The initial load of one retailer, with fakes for the site and the database."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from pharmavique.offers.application.crawl import CrawlBudget, InitialLoad, record_refusal
from pharmavique.offers.application.ports import (
    FetchFailed,
    FetchResult,
    SaveResult,
    SitemapEntry,
    SourceBlocked,
)
from pharmavique.offers.domain.health import Health
from pharmavique.offers.domain.model import Availability, JobType, ListingCategory, RunStatus
from pharmavique.offers.domain.page import ParsedProduct

NOW = datetime(2026, 11, 23, tzinfo=UTC)


def product(
    source_id: str, url: str, category_path: tuple[str, ...] = ("Medicines", "Pain Relief")
) -> ParsedProduct:
    return ParsedProduct(
        source_id=source_id,
        url=url,
        name=f"Product {source_id}",
        language="en",
        brand=None,
        category_path=category_path,
        description=None,
        ingredients_text=None,
        barcode=None,
        image_urls=(),
        price=Decimal("10"),
        currency="SAR",
        availability=Availability.IN_STOCK,
        pack_text=None,
        dosage_form_text=None,
    )


class FakeSitemap:
    def __init__(self, urls: list[str], error: Exception | None = None) -> None:
        self.urls = urls
        self.error = error

    async def entries(self) -> list[SitemapEntry]:
        if self.error is not None:
            raise self.error
        return [SitemapEntry(u) for u in self.urls]


class FakeFetcher:
    def __init__(self, answers: dict[str, FetchResult | Exception]) -> None:
        self.answers = answers
        self.asked: list[str] = []

    async def get(self, url: str) -> FetchResult:
        self.asked.append(url)
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


class FakeStore:
    def __init__(self, known: set[str] | None = None, week: list[int] | None = None) -> None:
        self.known = known or set()
        self.week = week or []  # product addresses seen by the runs of the last 7 days
        self.errors: dict[int, dict[str, str]] = {}
        self.asked_since: datetime | None = None
        self.saved: list[tuple[ParsedProduct, ListingCategory]] = []
        self.skipped: list[tuple[str, str]] = []
        self.runs: list[tuple[JobType, RunStatus | None, dict[str, int]]] = []

    async def ensure_retailer(self) -> None:
        return None

    async def known_urls(self) -> set[str]:
        return set(self.known)

    async def save(
        self, product: ParsedProduct, category: ListingCategory, now: datetime
    ) -> SaveResult:
        self.saved.append((product, category))
        return SaveResult(new=True, price_changed=False, details_changed=False, quarantined=False)

    async def skip(self, url: str, reason: str, now: datetime) -> None:
        self.skipped.append((url, reason))

    async def start_run(self, job: JobType, now: datetime) -> int:
        self.runs.append((job, None, {}))
        return len(self.runs)

    async def finish_run(
        self,
        run_id: int,
        status: RunStatus,
        counters: dict[str, int],
        now: datetime,
        errors: dict[str, str] | None = None,
    ) -> None:
        job, _, _ = self.runs[run_id - 1]
        self.runs[run_id - 1] = (job, status, counters)
        self.errors[run_id] = dict(errors or {})

    async def recent_discovered(self, since: datetime) -> list[int]:
        self.asked_since = since
        return list(self.week)


def page(url: str) -> FetchResult:
    return FetchResult(200, f"page of {url}".encode())


PATHS = {
    "lipstick": ("Beauty", "Makeup", "Lips"),
    "thermometer": ("Medical Devices", "Thermometers"),
    "vitamin": ("Vitamins & Supplements",),
    "mystery": ("Weekly Deals",),
}


def parse_all(html: str, url: str) -> ParsedProduct | None:
    if "skip-me" in url:
        return None
    name = url.rsplit("/", 1)[-1]
    return product(name, url, PATHS.get(name, ("Medicines", "Pain Relief")))


def run(urls, answers, store, budget=None):
    use = InitialLoad(FakeSitemap(urls), FakeFetcher(answers), store, parse_all, lambda: NOW)
    return use.run(budget or CrawlBudget())


async def test_every_new_address_is_fetched_parsed_classified_and_saved() -> None:
    urls = ["https://s/a/1", "https://s/a/2"]
    store = FakeStore()
    task = run(urls, {u: page(u) for u in urls}, store)

    report = await task

    assert [p.source_id for p, _ in store.saved] == ["1", "2"]
    assert all(category is ListingCategory.MEDICINE for _, category in store.saved)
    assert report.status is RunStatus.COMPLETE
    assert report.counters["new"] == 2
    assert store.runs[0][1] is RunStatus.COMPLETE


async def test_addresses_already_stored_are_not_fetched_again_so_a_stopped_run_resumes() -> None:
    urls = ["https://s/a/1", "https://s/a/2", "https://s/a/3"]
    store = FakeStore(known={"https://s/a/1", "https://s/a/2"})
    fetcher_answers: dict[str, FetchResult | Exception] = {"https://s/a/3": page("https://s/a/3")}
    use = InitialLoad(
        FakeSitemap(urls), FakeFetcher(fetcher_answers), store, parse_all, lambda: NOW
    )

    report = await use.run(CrawlBudget())

    assert [p.source_id for p, _ in store.saved] == ["3"]
    assert report.status is RunStatus.COMPLETE


async def test_a_page_that_is_not_a_product_is_remembered_and_not_asked_again() -> None:
    urls = ["https://s/skip-me", "https://s/a/1"]
    store = FakeStore()
    task = run(urls, {u: page(u) for u in urls}, store)

    report = await task

    assert store.skipped == [("https://s/skip-me", "not_a_product")]
    assert report.counters["skipped"] == 1
    assert report.status is RunStatus.COMPLETE


async def test_a_gone_page_is_remembered() -> None:
    store = FakeStore()
    answers = {"https://s/a/1": FetchResult(404, b"")}
    task = run(["https://s/a/1"], answers, store)

    report = await task

    assert store.skipped == [("https://s/a/1", "gone")]
    assert report.status is RunStatus.COMPLETE


async def test_a_block_ends_the_run_at_once_and_is_never_retried() -> None:
    urls = ["https://s/a/1", "https://s/a/2", "https://s/a/3"]
    answers: dict[str, FetchResult | Exception] = {
        urls[0]: page(urls[0]),
        urls[1]: SourceBlocked("HTTP 429"),
        urls[2]: page(urls[2]),
    }
    store = FakeStore()
    fetcher = FakeFetcher(answers)
    use = InitialLoad(FakeSitemap(urls), fetcher, store, parse_all, lambda: NOW)

    report = await use.run(CrawlBudget())

    assert report.status is RunStatus.BLOCKED
    assert report.message == "HTTP 429"
    assert fetcher.asked == urls[:2]
    assert [p.source_id for p, _ in store.saved] == ["1"]


async def test_a_failed_page_is_counted_and_the_run_is_not_complete() -> None:
    urls = ["https://s/a/1", "https://s/a/2"]
    answers: dict[str, FetchResult | Exception] = {
        urls[0]: FetchFailed("boom"),
        urls[1]: page(urls[1]),
    }
    store = FakeStore()
    task = run(urls, answers, store)

    report = await task

    assert report.counters["failed"] == 1
    assert report.status is RunStatus.PARTIAL
    assert [p.source_id for p, _ in store.saved] == ["2"]


async def test_the_limit_stops_the_run_early_and_it_is_partial() -> None:
    urls = [f"https://s/a/{i}" for i in range(5)]
    store = FakeStore()
    task = run(urls, {u: page(u) for u in urls}, store, CrawlBudget(limit=2))

    report = await task

    assert len(store.saved) == 2
    assert report.status is RunStatus.PARTIAL
    assert report.counters["remaining"] == 3


async def test_nothing_in_the_sitemap_is_a_failed_run() -> None:
    task = run([], {}, FakeStore())

    assert (await task).status is RunStatus.FAILED


async def test_only_medicines_are_kept_and_other_products_are_remembered_and_not_asked_again() -> (
    None
):
    # Owner's decision 2026-12-11: drugs only. A cosmetic, a device or a supplement is never
    # stored as a listing; its address is remembered so the next run does not fetch it again.
    names = ["panadol", "lipstick", "thermometer", "vitamin"]
    urls = [f"https://s/p/{n}" for n in names]
    store = FakeStore()

    report = await run(urls, {u: page(u) for u in urls}, store)

    assert [p.source_id for p, _ in store.saved] == ["panadol"]
    assert store.skipped == [
        ("https://s/p/lipstick", "not_a_drug"),
        ("https://s/p/thermometer", "not_a_drug"),
        ("https://s/p/vitamin", "not_a_drug"),
    ]
    assert report.counters["not_a_drug"] == 3
    assert report.counters["category_cosmetic"] == 1
    assert report.status is RunStatus.COMPLETE


async def test_a_product_whose_category_is_unknown_is_set_aside_apart_from_non_drugs() -> None:
    # Not stored and not called a non-drug: its own reason, so it can be looked at again once
    # the category rules know its path.
    url = "https://s/p/mystery"
    store = FakeStore()

    report = await run([url], {url: page(url)}, store)

    assert store.saved == []
    assert store.skipped == [(url, "unclassified")]
    assert report.counters["unclassified"] == 1


async def test_a_healthy_run_says_so_and_compares_with_the_last_seven_days() -> None:
    urls = [f"https://s/a/{i}" for i in range(3)]
    store = FakeStore(week=[3, 3, 4])

    report = await run(urls, {u: page(u) for u in urls}, store)

    assert report.health.health is Health.OK
    assert store.asked_since == NOW - timedelta(days=7)


async def test_far_fewer_addresses_than_this_week_is_degraded_and_says_why() -> None:
    urls = ["https://s/a/1"]
    store = FakeStore(week=[10, 10, 10])

    report = await run(urls, {u: page(u) for u in urls}, store)

    assert report.health.health is Health.DEGRADED
    assert report.health.reason is not None


async def test_a_sitemap_that_cannot_be_read_is_a_recorded_failed_run_not_a_crash() -> None:
    store = FakeStore()
    use = InitialLoad(
        FakeSitemap([], FetchFailed("sitemap answered 500")),
        FakeFetcher({}),
        store,
        parse_all,
        lambda: NOW,
    )

    report = await use.run(CrawlBudget())

    assert report.status is RunStatus.FAILED
    assert report.health.health is Health.ZERO
    assert store.runs[0][1] is RunStatus.FAILED
    assert store.errors[1] == {"sitemap": "sitemap answered 500"}


async def test_a_refusal_mid_run_is_recorded_with_its_reason() -> None:
    urls = ["https://s/a/1"]
    store = FakeStore()

    report = await run(urls, {urls[0]: SourceBlocked("HTTP 403 for https://s/a/1")}, store)

    assert report.health.health is Health.BLOCKED
    assert store.errors[1] == {"blocked": "HTTP 403 for https://s/a/1"}


async def test_a_refusal_before_the_first_page_is_still_a_recorded_blocked_run() -> None:
    # robots.txt could not be read, or answered 403: nothing is fetched, but the run is written
    # down, so a day of refusals is a row and not a silence
    store = FakeStore()

    report = await record_refusal(store, NOW, "robots.txt could not be reached")

    assert report.status is RunStatus.BLOCKED
    assert report.health.health is Health.BLOCKED
    assert store.runs == [(JobType.DISCOVER, RunStatus.BLOCKED, {})]
    assert store.errors[1] == {"blocked": "robots.txt could not be reached"}
