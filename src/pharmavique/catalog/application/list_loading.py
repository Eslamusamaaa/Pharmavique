"""Use case: keep the rows of an official SFDA list in the catalog and link them to products.

Safe to repeat: a list is replaced as a whole, so loading the same rows again changes nothing.

Lists about shortages and safety also publish an event for each product that a row names for the
first time, so the people who saved that product can be told. Only certain links count: a
"possible" one shares an ingredient and would tell people about drugs they do not have. Safety
alerts are the exception, because SFDA writes them about a substance: the event then says so.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import urljoin

from pharmavique.catalog.contracts.events import ProductNoticePublished
from pharmavique.catalog.domain.list_facets import facets_for
from pharmavique.catalog.domain.list_linking import (
    LinkableProduct,
    ProductLinkIndex,
    RowLink,
    link_scope,
)
from pharmavique.shared_kernel.events import IntegrationEvent
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.ports import Clock

# The lists that notify, and the column that says what a row is about (none: the list says it all).
NOTICE_TITLES: Mapping[str, str | None] = {
    "drug-shortage": None,
    "drug-shortage-resolved": None,
    "safety-alert": "Title",
    "dhpc": "Safety information",
    "drugs-circulars": None,
    "safety-labeling": "Updated Section",
}
MAX_TITLE = 200
# More new pairs than this in one load is a change on the site or in the linking, not news. A
# notification cannot be recalled, so none is sent.
MAX_NOTICES = 1000
# A row that carries an older date is not news, even when we link it for the first time.
NEWS_DAYS = 90


@dataclass(frozen=True, slots=True)
class SourceListRow:
    key: str
    entity_key: str
    link: str | None
    cells: tuple[tuple[str, str], ...]  # (column label, value), as the site shows them
    list_page: int
    source: str
    source_ref: str
    snapshot_id: str
    fetched_at: datetime | None
    trust: str
    detail: tuple[tuple[str, str], ...] = ()  # (label, value) from the row's detail page, if any
    facets: Mapping[str, str] = field(default_factory=dict)  # clean values to filter by


def _is_old(cells: Mapping[str, str], now: datetime) -> bool:
    """True when the row says when it was published and that is long ago. The site writes the day
    ("2026-11-04") or the month ("Sep,2022"); a row without a readable date is not called old."""
    for label, form in (("Date", "%Y-%m-%d"), ("Month", "%b,%Y")):
        try:
            published = datetime.strptime(cells.get(label, "").strip(), form).replace(tzinfo=UTC)
        except ValueError:
            continue
        return published < now - timedelta(days=NEWS_DAYS)
    return False


def _about(list_name: str, link: RowLink) -> str | None:
    """What the row says about the product, or None when that is not sure enough to tell people."""
    scope = link_scope(link.confidence, link.reason)
    if scope == "product" or (scope == "substance" and list_name == "safety-alert"):
        return scope
    return None


class SourceListStore(Protocol):
    async def linkable_products(self) -> list[LinkableProduct]: ...

    async def stored_links(self, list_name: str) -> list[tuple[str, RowLink]] | None:
        """(entity key, link) for each link of the stored list; None when it was never loaded."""
        ...

    async def replace(
        self,
        list_name: str,
        rows: Sequence[SourceListRow],
        links: Mapping[str, Sequence[RowLink]],
        events: Sequence[IntegrationEvent] = (),
    ) -> None:
        """Rows, links and events are stored together or not at all."""
        ...


@dataclass(frozen=True, slots=True)
class ListLoadReport:
    list_name: str
    rows: int
    rows_with_links: int
    matched_links: int
    possible_links: int
    notices: int = 0  # events published for products named for the first time
    notices_held: int = 0  # too many at once to be news: none was published


class LoadSourceList:
    def __init__(self, store: SourceListStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    async def run(self, list_name: str, rows: Sequence[SourceListRow]) -> ListLoadReport:
        index = ProductLinkIndex(await self._store.linkable_products())
        rows = [replace(row, facets=facets_for(list_name, dict(row.cells))) for row in rows]
        links = {row.key: index.link(list_name, dict(row.cells), row.detail) for row in rows}
        events = await self._notices(list_name, rows, links)
        held = len(events) if len(events) > MAX_NOTICES else 0
        if held:
            events = []
        await self._store.replace(list_name, rows, links, events)
        flat = [link for found in links.values() for link in found]
        return ListLoadReport(
            list_name=list_name,
            rows=len(rows),
            rows_with_links=sum(1 for found in links.values() if found),
            matched_links=sum(1 for link in flat if link.confidence == "matched"),
            possible_links=sum(1 for link in flat if link.confidence == "possible"),
            notices=len(events),
            notices_held=held,
        )

    async def _notices(
        self,
        list_name: str,
        rows: Sequence[SourceListRow],
        links: Mapping[str, Sequence[RowLink]],
    ) -> list[ProductNoticePublished]:
        if list_name not in NOTICE_TITLES:
            return []
        stored = await self._store.stored_links(list_name)
        if stored is None:
            return []  # the first load: everything is new to us, nothing is news
        seen = {
            (entity, link.register_number)
            for entity, link in stored
            if _about(list_name, link) is not None
        }
        title_column = NOTICE_TITLES[list_name]
        now = self._clock.now()
        events = []
        for row in rows:
            cells = dict(row.cells)
            if _is_old(cells, now):
                continue
            title = cells.get(title_column, "").strip() if title_column else ""
            for link in links[row.key]:
                pair = (row.entity_key, link.register_number)
                about = _about(list_name, link)
                if about is None or pair in seen:
                    continue
                seen.add(pair)
                events.append(
                    ProductNoticePublished(
                        occurred_at=now,
                        market=Market.SA,
                        register_number=link.register_number,
                        list_name=list_name,
                        about=about,
                        title=title[:MAX_TITLE] or None,
                        source_url=urljoin(row.source_ref, row.link) if row.link else None,
                    )
                )
        return events
