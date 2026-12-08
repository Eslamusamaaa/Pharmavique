"""`SfdaSiteLookup`: search SFDA's official drug list on sfda.gov.sa by trade name, live.

The assistant uses it after our own copy of the registry found nothing, so "not in the SFDA drug
list" rests on the site itself and not only on a copy that may be days old. One plain GET of
`/en/drugs-list?TradeName=<name>` (the same list page the daily crawler reads; robots.txt allows
it), a clear User-Agent, at most one request every `min_gap` seconds, and answers kept for an hour.
Questions asked at the same time take turns; one that would wait more than `max_wait` seconds
for its turn is told the check failed (audit 2026-12-07: a slow site made every question wait
up to 12 s per question ahead of it), and a name asked while it waited is read from the answers.

A page that is neither a result table nor the site's "No Results Found" is an error, never "not
found": a failing site must not turn into a claim about a drug.
"""

import asyncio
import time
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from pharmavique.foundation.http.client import async_client

BASE_URL = "https://www.sfda.gov.sa"
USER_AGENT = "DrugRegistrySync/0.1 (polite research crawler; throttled; honours robots.txt)"
NO_RESULTS = "No Results Found"
_COLUMNS = {
    "scientific name": "scientific_name",
    "trade name": "trade_name_en",
    "strength": "strength",
    "doesage form": "dosage_form",  # the site's own spelling
    "price": "price",
}


class SfdaSiteError(Exception):
    """The site did not answer, or answered a page this code does not understand."""


def parse_results(html: str, base_url: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if table is None:
        if NO_RESULTS in soup.get_text(" "):
            return []
        raise SfdaSiteError("the SFDA drug list page has no result table")
    headers = [th.get_text(" ", strip=True).lower() for th in table.find_all("th")]
    rows: list[dict[str, Any]] = []
    for tr in table.find_all("tr"):
        cells = tr.find_all("td")
        if not cells:
            continue
        row: dict[str, Any] = {}
        for header, cell in zip(headers, cells, strict=False):
            field = _COLUMNS.get(header)
            if field is not None:
                row[field] = cell.get_text(" ", strip=True)
        link = tr.find("a", href=True)
        if link is not None:
            href = str(link["href"])
            row["source_ref"] = urljoin(base_url + "/", href)
            number = parse_qs(urlparse(href).query).get("id")
            if number:
                row["register_number"] = number[0]
        if row.get("trade_name_en"):
            rows.append({"register_number": row.pop("register_number", None), **row})
    if not rows:
        raise SfdaSiteError("the SFDA drug list table has no readable rows")
    return rows


class SfdaSiteSearch:
    def __init__(
        self,
        *,
        base_url: str = BASE_URL,
        client: httpx.AsyncClient | None = None,
        min_gap: float = 1.5,
        ttl: float = 3600.0,
        max_wait: float = 15.0,
        max_cached: int = 2000,
    ) -> None:
        """`max_wait`: how long a question may wait for its turn at the site before the check
        counts as failed ("could not check the site now"); `max_cached`: names kept at most."""
        self._base_url = base_url.rstrip("/")
        self._client = client or async_client(
            timeout=12.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        )
        self._min_gap = min_gap
        self._ttl = ttl
        self._max_wait = max_wait
        self._max_cached = max_cached
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def search_url(self, trade_name: str) -> str:
        return f"{self._base_url}/en/drugs-list?TradeName={quote(trade_name)}"

    async def lookup(self, trade_name: str, limit: int) -> list[dict[str, Any]]:
        name = " ".join(trade_name.split())
        url = self.search_url(name)
        key = name.lower()
        cached = self._fresh(key)
        if cached is not None:
            return cached[:limit]
        try:
            async with asyncio.timeout(self._max_wait):
                await self._lock.acquire()
        except TimeoutError:
            raise SfdaSiteError("the SFDA site check is busy, try again shortly") from None
        try:
            cached = self._fresh(key)  # asked by another question while this one waited
            if cached is not None:
                return cached[:limit]
            response = await self._fetch(url)
        finally:
            self._lock.release()
        records = self._records(response, name, url)
        self._keep(key, records)
        return records[:limit]

    def cached(self) -> int:
        """How many names are kept (for tests)."""
        return len(self._cache)

    def _fresh(self, key: str) -> list[dict[str, Any]] | None:
        cached = self._cache.get(key)
        if cached is not None and time.monotonic() - cached[0] < self._ttl:
            return cached[1]
        return None

    def _keep(self, key: str, records: list[dict[str, Any]]) -> None:
        self._cache.pop(key, None)
        self._cache[key] = (time.monotonic(), records)
        while len(self._cache) > self._max_cached:
            del self._cache[next(iter(self._cache))]  # the oldest answer goes first

    async def _fetch(self, url: str) -> httpx.Response:
        """One request, `min_gap` after the previous one; called with the lock held, so the site
        never sees two requests at once."""
        wait = self._min_gap - (time.monotonic() - self._last)
        if wait > 0:
            await asyncio.sleep(wait)
        self._last = time.monotonic()
        try:
            return await self._client.get(url, headers={"User-Agent": USER_AGENT})
        except httpx.HTTPError as error:
            raise SfdaSiteError(f"the SFDA site is unreachable: {type(error).__name__}") from error

    def _records(self, response: httpx.Response, name: str, url: str) -> list[dict[str, Any]]:
        if response.status_code != 200:
            raise SfdaSiteError(f"the SFDA site answered HTTP {response.status_code}")
        rows = parse_results(response.text, self._base_url)
        if rows:
            return [
                {**row, "title": f"{row['trade_name_en']} · قائمة أدوية الهيئة (SFDA)", "url": url}
                for row in rows
            ]
        return [
            {
                "found": 0,
                "searched": name,
                "result": "no drug with this trade name in SFDA's drug list",
                "title": f'بحث "{name}" في قائمة أدوية الهيئة (SFDA)',
                "url": url,
            }
        ]
