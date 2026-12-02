"""The values of the smart search: what its tools return, what the model picks, and what the person
gets back. Pure: no framework, no other context."""

from dataclasses import dataclass
from typing import Literal

# "name": the product's own name matched what was typed (or a spelling of it).
# "web": a health site names the product's active ingredient for what was asked.
Why = Literal["name", "web"]


@dataclass(frozen=True, slots=True)
class ProductFacts:
    """What a tool shows about one registered product."""

    register_number: str
    trade_name_en: str | None
    trade_name_ar: str | None
    ingredients: tuple[str, ...]
    dosage_form_en: str | None


@dataclass(frozen=True, slots=True)
class WebSource:
    """One page the web lookup returned, numbered for citing."""

    number: int
    title: str
    url: str
    snippet: str


@dataclass(frozen=True, slots=True)
class Pick:
    """One product the model chose, with why and (for "web") the source number it rests on."""

    register_number: str
    why: Why
    source: int | None


@dataclass(frozen=True, slots=True)
class Resolution:
    """The model's answer before our checks."""

    picks: tuple[Pick, ...]
    not_in_registry: tuple[str, ...]  # names the model believes the registry does not have


@dataclass(frozen=True, slots=True)
class SmartHit:
    register_number: str
    why: Why
    ingredient: str | None  # for "web": the active ingredient the source names
    source: int | None


@dataclass(frozen=True, slots=True)
class SmartResult:
    hits: tuple[SmartHit, ...]
    sources: tuple[WebSource, ...]  # only the sources a kept hit rests on
    not_in_registry: tuple[str, ...]  # names searched in the registry with no good match
    failed: bool = False  # the model failed or timed out: nothing was looked up, unlike "none"
