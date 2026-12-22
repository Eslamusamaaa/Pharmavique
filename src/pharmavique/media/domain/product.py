"""The drug a picture belongs to: media's own input type, filled in by an adapter."""

from dataclasses import dataclass

from pharmavique.shared_kernel.market import Market


@dataclass(frozen=True, slots=True)
class ProductRef:
    market: Market
    register_number: str
    trade_name_en: str | None
    trade_name_ar: str | None
    ingredient_names: tuple[str, ...]
    marketing_company: str | None
    strengths: tuple[str, ...] = ()  # as the registry states them, for example "500 mg"
