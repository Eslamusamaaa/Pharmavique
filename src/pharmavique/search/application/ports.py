"""Ports of the search application layer. Adapters live in `infrastructure`."""

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Protocol

from pharmavique.search.domain.documents import ProductKey, ProductToIndex, SearchDocument
from pharmavique.search.domain.lasa import LasaMatch
from pharmavique.search.domain.smart import ProductFacts, Resolution, SmartResult, WebSource
from pharmavique.shared_kernel.market import Market


@dataclass(frozen=True, slots=True)
class IndexHit:
    key: ProductKey
    score: float  # the signal's own score; the order of a hit list is its ranking
    text: str = ""  # the indexed term that matched best (a name, or the ingredients)


class SearchIndex(Protocol):
    """The projection search queries. Postgres is one adapter, memory is another."""

    async def upsert(self, documents: Sequence[SearchDocument]) -> None:
        """Insert or replace by key. Repeating a batch changes nothing."""
        ...

    async def find_exact(
        self, market: Market, register_number: str, include_withdrawn: bool
    ) -> list[IndexHit]: ...

    async def find_similar(
        self,
        market: Market,
        text: str,
        limit: int,
        min_score: float,
        include_withdrawn: bool,
    ) -> list[IndexHit]:
        """Trigram similarity of normalized `text` to names and ingredients, best first."""
        ...


class ProductSource(Protocol):
    """Where products come from. The adapter reads the catalog's published contract."""

    def pages(self, market: Market, page_size: int) -> AsyncIterator[Sequence[ProductToIndex]]: ...


@dataclass(frozen=True, slots=True)
class ProductNames:
    """A product's trade names, as the similar-names index reads them."""

    register_number: str
    en: str | None
    ar: str | None


@dataclass(frozen=True, slots=True)
class StoredSimilarNames:
    """The look-alike names of one product, computed by the weekly refresh."""

    register_number: str
    english: tuple[LasaMatch, ...]
    arabic: tuple[LasaMatch, ...]


class NameSource(Protocol):
    """Every product's trade names. The adapter reads the catalog's published contract."""

    async def names(self, market: Market) -> Sequence[ProductNames]: ...


class SimilarNameStore(Protocol):
    async def replace(self, market: Market, rows: Sequence[StoredSimilarNames]) -> None:
        """Replace every row of the market at once (readers see the old rows or the new ones)."""
        ...

    async def find(self, market: Market, register_number: str) -> StoredSimilarNames | None:
        """The stored look-alikes of one product, or None when it was not computed."""
        ...

    async def find_many(
        self, market: Market, register_numbers: Sequence[str]
    ) -> dict[str, StoredSimilarNames]:
        """The stored look-alikes of these products; one that was not computed is absent."""
        ...


class ProductFactsReader(Protocol):
    """Names, ingredients and form of registered products (the catalog, through its contract)."""

    async def facts(self, market: Market, register_numbers: list[str]) -> list[ProductFacts]: ...


class WebLookup(Protocol):
    """Health sites on the web, searched with product, ingredient or topic words only (never
    anything about the person). Each result is `{"title", "url", "snippet"}`, unverified."""

    async def lookup(self, query: str, limit: int) -> list[dict[str, str]]: ...


class SmartTools(Protocol):
    """What the smart search's model may call. Every call is recorded, so the use case can check
    the model's answer against what the tools really returned."""

    async def search_names(self, names: list[str]) -> dict[str, list[tuple[ProductFacts, float]]]:
        """Registered products whose names (or ingredients) look like each name, with a 0-1
        score."""
        ...

    async def products_with_ingredient(
        self, ingredients: list[str]
    ) -> dict[str, list[ProductFacts]]:
        """Registered products that contain each active ingredient (one-ingredient products
        first)."""
        ...

    async def web_lookup(self, query: str) -> list[WebSource]:
        """Health-site pages for the query, numbered for citing; empty without a web search."""
        ...


class ProductResolver(Protocol):
    """A model that works out which registered products a search means, using only `tools`."""

    async def resolve(self, query: str, tools: SmartTools) -> Resolution: ...


class SmartLookup(Protocol):
    """The smart search as the API calls it (`SmartSearch`)."""

    async def resolve(self, query: str, limit: int) -> SmartResult: ...
