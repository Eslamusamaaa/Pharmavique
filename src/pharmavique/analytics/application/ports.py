"""What the analytics read model needs from the outside."""

from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from typing import Protocol

from pharmavique.analytics.domain.company import CompanyCount
from pharmavique.analytics.domain.market import MarketProduct
from pharmavique.analytics.domain.radar import MarketEvent, ProjectionStatus, RadarItem
from pharmavique.shared_kernel.market import Market


class MarketSource(Protocol):
    """Every product of a market, in pages (the catalog, through its published contract)."""

    def pages(self, market: Market, page_size: int) -> AsyncIterator[Sequence[MarketProduct]]: ...


class AnalyticsStore(Protocol):
    async def replace_products(
        self, market: str, products: Sequence[MarketProduct], built_at: datetime
    ) -> None:
        """Swap the market's rows for these in one transaction (readers never see half)."""
        ...

    async def products_with_ingredient(
        self, market: str, ingredient: str, limit: int
    ) -> list[MarketProduct]: ...

    async def add_event(self, event: MarketEvent) -> bool:
        """Keep the event; False when this event id was already kept (re-delivery)."""
        ...

    async def company_counts(self, market: str) -> list[CompanyCount]:
        """Every marketing company name of the market, as the registry writes it."""
        ...

    async def products_of(self, market: str, companies: Sequence[str]) -> list[MarketProduct]:
        """Every product of these marketing company names."""
        ...

    async def rivals_of(self, market: str, companies: Sequence[str]) -> list[MarketProduct]:
        """Listed products of everyone else whose ingredient set one of these companies sells."""
        ...

    async def radar(
        self,
        market: str,
        ingredient: str | None,
        since: datetime,
        limit: int,
        companies: Sequence[str] | None = None,
    ) -> list[RadarItem]: ...

    async def first_built_at(self, market: str) -> datetime | None: ...

    async def status(self, market: str, now: datetime) -> ProjectionStatus: ...
