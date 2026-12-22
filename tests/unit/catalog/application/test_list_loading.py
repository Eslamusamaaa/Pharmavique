from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

import pytest

from pharmavique.catalog.application import list_loading
from pharmavique.catalog.application.list_loading import LoadSourceList, SourceListRow
from pharmavique.catalog.contracts.events import ProductNoticePublished
from pharmavique.catalog.domain.list_linking import LinkableProduct, ProductLinkIndex, RowLink
from pharmavique.shared_kernel.events import IntegrationEvent

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


class Clock:
    def now(self) -> datetime:
        return NOW


class FakeStore:
    def __init__(self, stored: list[tuple[str, RowLink]] | None = None) -> None:
        self.replaced: list[tuple[str, int, dict[str, int]]] = []
        self.stored = stored
        self.events: list[IntegrationEvent] = []

    async def stored_links(self, list_name: str) -> list[tuple[str, RowLink]] | None:
        return self.stored

    async def linkable_products(self) -> list[LinkableProduct]:
        return [LinkableProduct.build("1", "TOPAMAX 25 MG", ("TOPIRAMATE",))]

    async def replace(
        self,
        list_name: str,
        rows: Sequence[SourceListRow],
        links: Mapping[str, Sequence[RowLink]],
        events: Sequence[IntegrationEvent] = (),
    ) -> None:
        self.events.extend(events)
        self.replaced.append((list_name, len(rows), {k: len(v) for k, v in links.items()}))


def row(key: str, **cells: str) -> SourceListRow:
    return SourceListRow(
        key=key,
        entity_key=key,
        link=None,
        cells=tuple((label.replace("_", " "), value) for label, value in cells.items()),
        list_page=0,
        source="sfda-list-x",
        source_ref="ref",
        snapshot_id="run",
        fetched_at=None,
        trust="official",
    )


async def test_rows_are_stored_and_the_report_counts_links_by_confidence() -> None:
    store = FakeStore()
    report = await LoadSourceList(store, Clock()).run(
        "safety-labeling",
        [
            row("a", Trade_Name="Topamax", Scientific_Name="Topiramate"),
            row("b", Trade_Name="Unknown", Scientific_Name="Topiramate"),
        ],
    )
    assert store.replaced == [("safety-labeling", 2, {"a": 1, "b": 0})]
    assert (report.rows, report.rows_with_links) == (2, 1)
    assert (report.matched_links, report.possible_links) == (1, 0)


SURE = RowLink("1", "matched", "why")
LABEL_ROW = row(
    "a", Trade_Name="Topamax", Scientific_Name="Topiramate", Updated_Section="4.4 Warnings"
)


async def test_a_product_named_for_the_first_time_publishes_one_event() -> None:
    store = FakeStore(stored=[("older", SURE)])
    report = await LoadSourceList(store, Clock()).run("safety-labeling", [LABEL_ROW, LABEL_ROW])

    (event,) = store.events
    assert isinstance(event, ProductNoticePublished)
    assert (event.register_number, event.list_name) == ("1", "safety-labeling")
    assert (event.title, event.about, event.occurred_at) == ("4.4 Warnings", "product", NOW)
    assert report.notices == 1


@pytest.mark.parametrize("stored", [None, [("a", SURE)]], ids=["first load", "already known"])
async def test_a_first_load_or_a_known_row_publishes_nothing(
    stored: list[tuple[str, RowLink]] | None,
) -> None:
    store = FakeStore(stored)
    await LoadSourceList(store, Clock()).run("safety-labeling", [LABEL_ROW])
    assert store.events == []


async def test_a_list_that_is_not_about_shortages_or_safety_publishes_nothing() -> None:
    store = FakeStore(stored=[])
    await LoadSourceList(store, Clock()).run("drug-companies", [LABEL_ROW])
    assert store.events == []


async def test_a_possible_link_does_not_publish(monkeypatch: pytest.MonkeyPatch) -> None:
    def only_possible(*_: object) -> list[RowLink]:
        return [RowLink("1", "possible", "same substance")]

    monkeypatch.setattr(ProductLinkIndex, "link", only_possible)
    store = FakeStore(stored=[])
    await LoadSourceList(store, Clock()).run("safety-labeling", [LABEL_ROW])
    assert store.events == []


async def test_too_many_new_notices_at_once_are_held_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(list_loading, "MAX_NOTICES", 0)
    store = FakeStore(stored=[])
    report = await LoadSourceList(store, Clock()).run("safety-labeling", [LABEL_ROW])
    assert store.events == []
    assert store.replaced  # the rows themselves are still loaded
    assert (report.notices, report.notices_held) == (0, 1)


@pytest.mark.parametrize(
    ("column", "value", "count"),
    [("Date", "2026-12-01", 1), ("Date", "2021-02-11", 0), ("Month", "Sep,2022", 0)],
)
async def test_a_row_with_an_old_date_is_not_news(column: str, value: str, count: int) -> None:
    store = FakeStore(stored=[])
    cells = {"Trade_Name": "Topamax", "Scientific_Name": "Topiramate", column: value}
    await LoadSourceList(store, Clock()).run("safety-labeling", [row("a", **cells)])
    assert len(store.events) == count


async def test_a_safety_alert_about_a_substance_says_it_is_about_the_substance() -> None:
    store = FakeStore(stored=[])
    alert = row("a", Title="Safety Signal of Topiramate and the Risk of X", Date="2026-12-01")
    await LoadSourceList(store, Clock()).run("safety-alert", [alert])

    (event,) = store.events
    assert isinstance(event, ProductNoticePublished)
    assert (event.about, event.title) == (
        "substance",
        "Safety Signal of Topiramate and the Risk of X",
    )
