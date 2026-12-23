"""One company's side of the registry: what it sells, and who else sells the same thing.

"The same" here is what the registry states: the same active ingredients, the same strength of each
("1 g" and "1000 mg" are one strength) and the same dosage form. It compares registry rows; it does
not say that one product can replace another. A row that states no strength or no form is not
compared.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from pharmavique.analytics.domain.market import (
    NOT_STATED,
    IngredientLine,
    MarketProduct,
    PriceRange,
    price_ranges,
    ranked,
)
from pharmavique.shared_kernel.quantities import unit_of

TOP_RIVALS = 10
# Exact factors to one base unit. Nothing else is converted: a percent does not say of what, and an
# international unit is not a mass.
_MASS = {"kg": Fraction(10**6), "g": Fraction(1000), "mg": Fraction(1), "mcg": Fraction(1, 1000)}
_VOLUME = {"l": Fraction(1000), "ml": Fraction(1)}
_NO_PRICE = Decimal("Infinity")


def company_key(name: str) -> str:
    """A name without letter case, spaces and punctuation: "AbbVie Inc" and "ABBVIE Inc." are one
    company. Two different legal names ("Abbvie Limited") stay two companies."""
    return "".join(ch for ch in name.casefold() if ch.isalnum())


@dataclass(frozen=True, slots=True)
class CompanyCount:
    """One marketing company name as the registry writes it."""

    name: str
    listed: int
    withdrawn: int


@dataclass(frozen=True, slots=True)
class Company:
    name: str  # the spelling most of its products have
    spellings: tuple[str, ...]
    listed: int
    withdrawn: int


def merge_spellings(rows: Iterable[CompanyCount]) -> tuple[Company, ...]:
    """Companies, those with the most registered products first."""
    by_key: dict[str, list[CompanyCount]] = defaultdict(list)
    for row in rows:
        by_key[company_key(row.name)].append(row)
    companies = []
    for spellings in by_key.values():
        spellings.sort(key=lambda r: (-r.listed, r.name))
        companies.append(
            Company(
                name=spellings[0].name,
                spellings=tuple(r.name for r in spellings),
                listed=sum(r.listed for r in spellings),
                withdrawn=sum(r.withdrawn for r in spellings),
            )
        )
    return tuple(sorted(companies, key=lambda c: (-c.listed, c.name)))


def find_companies(
    companies: Sequence[Company], query: str | None, limit: int
) -> tuple[Company, ...]:
    """Companies whose name contains the text; a name that starts with it comes first."""
    wanted = company_key(query or "")
    found = [c for c in companies if wanted in company_key(c.name)]
    found.sort(key=lambda c: not company_key(c.name).startswith(wanted))
    return tuple(found[:limit])


@dataclass(frozen=True, slots=True)
class CompanyOverview:
    company: str
    listed: int
    withdrawn: int
    ingredient_sets: int
    without_price: int
    forms: tuple[tuple[str, int], ...]
    price_ranges: tuple[PriceRange, ...]
    products: tuple[MarketProduct, ...]  # by trade name


def _name(product: MarketProduct) -> str:
    return (product.trade_name_en or product.trade_name_ar or "").casefold()


def build_overview(company: str, products: Sequence[MarketProduct]) -> CompanyOverview:
    listed = [p for p in products if p.listed]
    return CompanyOverview(
        company=company,
        listed=len(listed),
        withdrawn=len(products) - len(listed),
        ingredient_sets=len({p.combination for p in listed if p.combination}),
        without_price=sum(p.price_amount is None for p in listed),
        forms=ranked(Counter(p.form_key for p in listed)),
        price_ranges=price_ranges(listed),
        products=tuple(sorted(products, key=lambda p: (_name(p), p.register_number))),
    )


@dataclass(frozen=True, slots=True)
class RivalCell:
    """One ingredient set, strength and form the company sells, and who else does."""

    ingredients: tuple[str, ...]
    strength_key: str
    dosage_form: str
    mine: tuple[MarketProduct, ...]
    rivals: tuple[MarketProduct, ...]  # the lowest price first
    companies: int
    my_prices: tuple[PriceRange, ...]
    rival_prices: tuple[PriceRange, ...]


@dataclass(frozen=True, slots=True)
class RivalView:
    cells: tuple[RivalCell, ...]  # the most rival companies first
    alone: int  # cells no other company sells
    not_compared: int  # own products that state no strength, form or ingredient
    top_rivals: tuple[tuple[str, int], ...]  # company, and in how many cells it is met


_Strength = tuple[str, str]  # kind of unit, exact amount in it
_Cell = tuple[tuple[str, ...], tuple[_Strength, ...], str]


def _strength(line: IngredientLine) -> _Strength:
    written = " ".join((line.unit or "").lower().split())
    try:
        amount = Fraction(Decimal((line.strength or "").strip()))
    except (InvalidOperation, ValueError, OverflowError):
        return f"as written: {written}", (line.strength or "").strip().lower()
    top, _, bottom = written.partition("/")
    mass = _MASS.get(unit_of(top) or "")
    if mass is not None and not bottom:
        return "mass", str(amount * mass)
    volume = _VOLUME.get(unit_of(bottom) or bottom)
    if mass is not None and volume is not None:
        return "mass per volume", str(amount * mass / volume)
    return written, str(amount)


def _cell(product: MarketProduct) -> _Cell | None:
    if not product.combination or product.form_key == NOT_STATED:
        return None
    if any(not line.strength for line in product.ingredients):
        return None
    strengths = sorted((line.name.strip().upper(), _strength(line)) for line in product.ingredients)
    return product.combination, tuple(s for _, s in strengths), product.form_key


def _by_price(products: Iterable[MarketProduct]) -> tuple[MarketProduct, ...]:
    return tuple(
        sorted(
            products,
            key=lambda p: (
                _NO_PRICE if p.price_amount is None else p.price_amount,
                _name(p),
                p.register_number,
            ),
        )
    )


def compare_with_rivals(
    mine: Sequence[MarketProduct], others: Sequence[MarketProduct]
) -> RivalView:
    own: dict[_Cell, list[MarketProduct]] = defaultdict(list)
    not_compared = 0
    for product in mine:
        if not product.listed:
            continue
        cell = _cell(product)
        if cell is None:
            not_compared += 1
        else:
            own[cell].append(product)

    met: dict[_Cell, list[MarketProduct]] = defaultdict(list)
    for product in others:
        cell = _cell(product) if product.listed else None
        if cell in own:
            met[cell].append(product)

    cells = []
    seen_in: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for key, products in own.items():
        rivals = _by_price(met[key])
        names = {company_key(p.marketing_company): p.marketing_company for p in rivals
                 if p.marketing_company}  # fmt: skip
        for company, name in names.items():
            seen_in[company] += 1
            spelling.setdefault(company, name)
        cells.append(
            RivalCell(
                ingredients=key[0],
                strength_key=products[0].strength_key,
                dosage_form=key[2],
                mine=_by_price(products),
                rivals=rivals,
                companies=len(names),
                my_prices=price_ranges(products),
                rival_prices=price_ranges(rivals),
            )
        )
    cells.sort(key=lambda c: (-c.companies, c.ingredients, c.strength_key, c.dosage_form))
    top = ranked(Counter({spelling[company]: count for company, count in seen_in.items()}))
    return RivalView(
        cells=tuple(cells),
        alone=sum(not c.rivals for c in cells),
        not_compared=not_compared,
        top_rivals=top[:TOP_RIVALS],
    )
