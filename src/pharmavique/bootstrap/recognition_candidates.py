"""`CandidateFinder` for recognition over search and catalog contracts (composition root)."""

import re
from collections import Counter
from decimal import Context, Decimal, InvalidOperation
from typing import Literal

from pharmavique.catalog.contracts.queries import CatalogQueries, ProductCard
from pharmavique.recognition.domain.scans import (
    CandidateIngredient,
    MatchCandidate,
    stated_words,
    without_stated,
)
from pharmavique.search.contracts.queries import ProductSearch, SearchQuery
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.names import NAME_NOISE, brand_words
from pharmavique.shared_kernel.quantities import (
    UNIT_PATTERN,
    ascii_digits,
    plain_amounts,
    unit_of,
)
from pharmavique.shared_kernel.text import normalize_text

# The search ranks by name only, so every product of a brand ties ("Augmentin 1 g tablets" gave
# three suspensions). More are fetched, and the strength and form read on the box or prescription
# decide the order among them.
POOL = 25
FULL_NAME = 0.95  # what the search gives a name that was read in full
_AMOUNT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(mg|mcg|\u00b5g|\u03bcg|ug|micrograms?|microgm|g|gm|ml|iu)?\b",
    re.IGNORECASE,
)
# the number of "Vitamin D3", "B-12" or "PROSTIN E2" belongs to the name ("C500 mg" does not)
_NUMBER_OF_A_NAME = re.compile(
    rf"(?<![A-Za-z0-9])[A-Za-z]-?\d{{1,2}}(?![\d.,]*\d|\s*(?:{UNIT_PATTERN})(?![A-Za-z]))",
    re.IGNORECASE,
)
_TO_MG = {"mg": Decimal(1), "mcg": Decimal("0.001"), "g": Decimal(1000), "iu": Decimal(1)}
# What a number written without its unit may be: mg, but "Euthyrox 50" is micrograms and
# "Augmentin 1" a gram.
_BARE = (Decimal(1), Decimal("0.001"), Decimal(1000))
# The first group a text names is its form: an inhaler or injection names a suspension or solution
# too ("Pressurised inhalation, suspension", "Powder for solution for injection").
_FORMS = (
    ("inhaler", ("inh", "inhaler", "inhalation", "inhaled", "evohaler", "accuhaler", "diskus")),
    ("injection", ("inj", "injection", "vial", "ampoule", "amp", "infusion", "حقن")),
    ("tablet", ("tab", "tabs", "tablet", "tablets", "caplet", "قرص", "أقراص", "اقراص")),
    ("capsule", ("cap", "caps", "capsule", "capsules", "كبسول", "كبسولة")),
    ("suppository", ("supp", "suppository", "suppositories", "لبوس")),
    ("liquid", ("syrup", "suspension", "susp", "solution", "drops", "شراب", "معلق")),
    ("topical", ("cream", "ointment", "gel", "lotion", "كريم", "مرهم")),
)
_FORM_WORDS = frozenset(word for _, spelled in _FORMS for word in spelled)
# a strength per volume ("250mg/5ml", "125MG-5ML") is a liquid's when no form is named
_PER_VOLUME = re.compile(r"\d\s*(?:mg|mcg|g|iu)\s*[/\\-]\s*\d*(?:\.\d+)?\s*ml\b", re.IGNORECASE)
_NUMBER = r"\d+(?:[.,]\d+)?"
# the same with its numbers; SFDA's details write micrograms per ml as "\u00b5/ml"
_AMOUNT_PER_VOLUME = re.compile(
    rf"({_NUMBER})\s*({UNIT_PATTERN}|\u00b5)\s*[/\\-]\s*({_NUMBER})?\s*(?:ml|\u0645\u0644)\b",
    re.IGNORECASE,
)
# the strengths of a combination ("80/12.5 mg", "10mg/160mg/12.5mg"), or an amount per volume
_JOINED = re.compile(
    rf"{_NUMBER}\s*(?:{UNIT_PATTERN})?(?:\s*[/+\-]\s*{_NUMBER}\s*(?:{UNIT_PATTERN})?)+",
    re.IGNORECASE,
)
# "100 mg/ml" says how strong a liquid is, "80mg/0.8ml" also how much one syringe or spoon holds
_PER_ONE_ML = re.compile(
    rf"{_NUMBER}\s*(?:{UNIT_PATTERN}|\u00b5)\s*[/\\-]\s*(?:ml|\u0645\u0644)\b", re.IGNORECASE
)


# "9.5 mg/24h", "5 mcg/hour": how long a patch gives it, which is no amount
_PER_TIME = re.compile(r"\s*(?:[/\\-]|\bper\b)\s*\d*\s*(?:h|hrs?|hours?|days?)\b", re.IGNORECASE)


# How often each amount is written: "10/10" is two amounts, and not the 10 of "10/20".
Amounts = Counter[Decimal]


def _plain(text: str) -> str:
    return _PER_TIME.sub(" ", plain_amounts(text))


def _amounts(text: str, bare: Decimal = _BARE[0]) -> Amounts:
    """The amounts written in a text, in mg (or IU); a number without a unit counts as `bare`."""
    found: Amounts = Counter()
    for number, unit in _AMOUNT.findall(_NUMBER_OF_A_NAME.sub(" ", _plain(text))):
        try:
            value = Decimal(number.replace(",", "."))
        except InvalidOperation:
            continue
        if unit.lower() == "ml":
            continue  # a volume: two suspensions "per 5 ml" share it whatever their strength
        found[(value * (_TO_MG[unit_of(unit) or "mg"] if unit else bare)).normalize()] += 1
    return found


def _per_ml(text: str) -> Amounts:
    """The strengths per volume written in a text, as mg (or IU) in one ml: "250mg/5ml" is 50. Two
    digits are kept, because the registry rounds ("0.67 g/ml" is a syrup's 10 g in 15 ml)."""
    found: Amounts = Counter()
    for number, unit, volume in _AMOUNT_PER_VOLUME.findall(ascii_digits(plain_amounts(text))):
        factor = _TO_MG.get("mcg" if unit == "\u00b5" else unit_of(unit) or "")
        size = Decimal((volume or "1").replace(",", "."))
        if factor is not None and size:
            amount = Decimal(number.replace(",", ".")) * factor
            found[(amount / size).normalize(Context(prec=2))] += 1
    return found


def _form(text: str) -> str | None:
    words = set(re.findall(r"[a-z؀-ۿ]+", text.lower()))
    return next((name for name, spelled in _FORMS if words & set(spelled)), None)


def _without_form(query: str) -> str:
    """The query without its form words: a form not in the registry's name ("Ventolin inhaler")
    would pull the name's score down, so it is compared, not searched. A query that is only form
    words and numbers ("INH 300 mg") is searched whole."""
    kept = [w for w in query.split() if w.lower().strip(".,()") not in _FORM_WORDS]
    rest = " ".join(kept)
    return rest if any(char.isalpha() for char in rest.replace("mg", "")) else query


# "b 10" is "B10" in normalized text, but not the pack of "1 g 14 tablets"
_LETTER_AND_NUMBER = re.compile(r"(?<!\d )\b([a-z]) (\d+)\b")


def _words(text: str) -> frozenset[str]:
    return frozenset(normalize_text(text).split())


def _stated(card: ProductCard) -> frozenset[str]:
    """What the registry states of a product beside its name, and "aqueous": boxes print it with a
    nasal spray's form, which the registry states without it."""
    forms = (card.dosage_form_en, card.dosage_form_ar)
    return stated_words(*card.ingredient_names, *forms, "aqueous")


def _is_its_name(text: str, card: ProductCard) -> bool:
    """Whether a text and a product's registered name differ only in what the registry states of
    that product: "Nasonex" is "NASONEX 0.05% NASAL SPRAY". An ingredient in the registered name
    must have been read: "Dawaa Health" alone names every product of that company."""
    read, stated = _name_words(text), _stated(card)
    form = stated_words(card.dosage_form_en, card.dosage_form_ar)
    return any(
        read - own <= stated and own - read <= form and _names_a_brand(" ".join(read & own))
        for own in (_name_words(card.trade_name_en), _name_words(card.trade_name_ar))
    )


def _name_words(name: str | None) -> frozenset[str]:
    """The words that make a name, without its strength. "B10" is one ("Engerix-B10")."""
    joined = _LETTER_AND_NUMBER.sub(r"\1\2", normalize_text(plain_amounts(name or "")))
    return frozenset(w for w in joined.split() if w not in NAME_NOISE and not w[0].isdigit())


def _names_a_brand(text: str) -> bool:
    return sum(len(word) for word in brand_words(text) if word.isalpha()) > 2


def _form_agrees(query: str, card: ProductCard) -> bool | None:
    """Whether the form read is the product's, or None when either is not known. A strength per
    volume with no form beside it is a syrup's, and maybe an injection's ("80mg/0.8ml")."""
    wanted, theirs = _form(query), _form(f"{_name(card)} {card.dosage_form_en or ''}")
    if wanted is None and _PER_VOLUME.search(query):
        if theirs in ("injection", "inhaler"):
            return None
        wanted = "liquid"
    return wanted == theirs if wanted and theirs else None


def _name(card: ProductCard) -> str:
    return f"{card.trade_name_en or ''} {card.trade_name_ar or ''}"


def _stated_strengths(card: ProductCard) -> Amounts:
    """Each ingredient's strength as SFDA's details state it, in mg (or IU). Empty when one has
    none or a unit per volume ("80 mg/ml" cannot be compared with "457mg/5ml" on a box)."""
    found: Amounts = Counter()
    for line in card.ingredients:
        factor = _TO_MG.get(unit_of(line.unit or "") or "")
        if line.strength is None or factor is None:
            return Counter()
        try:
            found[(Decimal(line.strength) * factor).normalize()] += 1
        except InvalidOperation:
            return Counter()
    return found


def _strength_views(card: ProductCard) -> list[Amounts]:
    """The product's strength as each source states it: its English name, its ingredients. The
    Arabic name only when neither states one: SFDA swapped the Arabic names of the two TAKEPRON
    capsules (the 15 mg one says "30 ملجم")."""
    views = [view for view in (_amounts(card.trade_name_en or ""), _stated_strengths(card)) if view]
    if not views and card.trade_name_ar:
        arabic = _amounts(card.trade_name_ar)
        views = [arabic] if arabic else []
    return views


Strength = Literal["same", "part", "other", "unknown"]


def _strength(read: Amounts, views: list[Amounts]) -> Strength:
    """How the strength read fits a product. `same`: one source states exactly what was read, or a
    combination's total ("Clavodar 1g" is 875 plus 125 mg). `part`: one holds the other (a box text
    that also lists the ingredients' amounts, a line that names one amount of a combination).
    `other`: no source agrees. Sharing one number is not agreeing: "5mg/8mg" shares the 5 with
    "5MG/4MG", "1000:500MG" the 500 with "500:250MG"."""
    if not read or not views:
        return "unknown"
    if any(view == read or read == Counter([sum(view.elements())]) for view in views):
        return "same"
    if any(view <= read or read <= view for view in views):
        return "part"
    return "other"


def _same_per_ml(query: str, card: ProductCard) -> bool:
    """Whether a strength read per volume is the product's: "20 mg/ml" is "CEFIX 100MG-5ML". It can
    only confirm. SFDA's details state per ml what is in 5 ml for some suspensions ("200 mg/ml"
    for AUGMENTIN 228 MG-5ML), so another number there proves nothing. Where both give a whole
    amount, that is compared instead: CLEXANE syringes of 40 mg and 80 mg hold the same per ml."""
    name = card.trade_name_en or ""
    if all(_amounts(_PER_ONE_ML.sub(" ", plain_amounts(text))) for text in (query, name)):
        return False
    stated = " ".join(f"{line.strength} {line.unit}," for line in card.ingredients)
    views = [view for view in (_per_ml(name), _per_ml(stated)) if view]
    return _strength(_per_ml(query), views) == "same"


def _joined(text: str) -> int:
    """How many strengths are written together: 2 in "80/12.5 mg"."""
    counts = (_amounts(found.group()).total() for found in _JOINED.finditer(_plain(text)))
    return max(counts, default=0)


def _read_strength(query: str, card: ProductCard) -> Strength:
    """How the strength of a read line fits a product, whichever unit a number without one has."""
    if _same_per_ml(query, card):
        return "same"
    views = _strength_views(card)
    fits = [_strength(_amounts(query, bare), views) for bare in _BARE]
    order: tuple[Strength, ...] = ("same", "part", "unknown", "other")
    best = next(kind for kind in order if kind in fits)
    # "80/12.5 mg" is not DIOSTAR 80 mg: a second ingredient was read. A name may itself write more
    # strengths than it has ingredients ("PLEGRIDY 63-94 mcg", a pack of two)
    theirs = max(len(card.ingredients), _joined(card.trade_name_en or ""))
    if best == "part" and card.ingredients and _joined(query) > theirs:
        return "other"
    return best


_STRENGTH_FIT: dict[Strength, float] = {"same": 0.1, "part": 0.03, "other": -0.4, "unknown": 0.0}
_BRAND_READ = 0.15


def _brand_read(query: str, card: ProductCard) -> bool:
    """Whether the first word of the product's name was read, letter by letter."""
    names = (brand_words(card.trade_name_en), brand_words(card.trade_name_ar))
    return any(name and name[0] in _words(query) for name in names)


def _fit(query: str, card: ProductCard) -> float:
    """How well the strength, the form and the brand read fit a product: a strength that was read
    counts most, another strength counts against it."""
    # another strength outweighs a plainer name: "Amoxil 250mg/5ml" scored 1.0 on the 125 mg
    # suspension's name and 0.79 on "AMOXIL ... FORTE 250MG-5ML"
    fit = _STRENGTH_FIT[_read_strength(query, card)]
    # another form is another product, whatever its name scores ("Amoxil 250mg/5ml" scored 0.95 on
    # the 250 mg capsule and 0.79 on the 250 mg/5 ml suspension)
    fit += {True: 0.08, False: -0.2, None: 0.0}[_form_agrees(query, card)]
    # "Zithromax 200 mg/5 ml" scored 0.54 on ZIMAX and 0.5 on its own, longer name
    return fit + (_BRAND_READ if _brand_read(query, card) else 0.0)


def _by_ingredient(query: str, card: ProductCard) -> bool:
    """The line names one of the product's active ingredients and none of its brand words: the
    search found the product through its ingredient, so it is one of several with it."""
    words = set(normalize_text(query).split())
    brand = set(brand_words(card.trade_name_en)) | set(brand_words(card.trade_name_ar))
    ingredients = {w for name in card.ingredient_names for w in normalize_text(name).split()}
    return bool(words & ingredients) and not words & brand


class SearchCandidateFinder:
    def __init__(
        self, search: ProductSearch, catalog: CatalogQueries, market: Market = Market.SA
    ) -> None:
        self._search = search
        self._catalog = catalog
        self._market = market

    async def _scored(self, text: str, limit: int) -> dict[str, tuple[ProductCard, float]]:
        """The products the search finds for a text, in its order, each with its name score."""
        result = await self._search.search(SearchQuery(text, self._market, limit, False))
        cards = await self._catalog.get_cards(
            self._market, [m.register_number for m in result.matches]
        )
        by_number = {card.register_number: card for card in cards}
        return {
            m.register_number: (card, max((reason.score for reason in m.reasons), default=0.0))
            for m in result.matches
            if (card := by_number.get(m.register_number)) is not None
        }

    async def _found(self, text: str, limit: int) -> dict[str, tuple[ProductCard, float]]:
        """The same, with the name also searched on its own. A box prints the ingredient and the
        form beside the name, and "Crestor Rosuvastatin 10 mg" found every other rosuvastatin and
        not Crestor (a real shelf, 2026-12-24). A word left out must be one the registry states of
        that very product: the box of "Penetro orodispersible" is not the plain tablet."""
        found = await self._scored(text, limit)
        stated = frozenset().union(*(_stated(card) for card, _ in found.values()))
        name = without_stated(text, stated)
        if name != text and _names_a_brand(name):
            beside = _words(text) - _words(name)
            for number, (card, score) in (await self._scored(name, limit)).items():
                if beside <= _stated(card) and score > found.get(number, (card, 0.0))[1]:
                    found[number] = (card, score)
        return {
            number: (card, max(score, FULL_NAME) if _is_its_name(text, card) else score)
            for number, (card, score) in found.items()
        }

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        query = plain_amounts(query)
        found = await self._found(_without_form(query), max(limit, POOL))
        ranked = [
            (score + _fit(query, card), -position, card, score)
            for position, (card, score) in enumerate(found.values())
        ]
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [
            MatchCandidate(
                card.register_number,
                card.trade_name_ar,
                card.trade_name_en,
                score,
                by_ingredient=_by_ingredient(query, card),
                strength_differs=_read_strength(query, card) == "other",
                form_differs=_form_agrees(query, card) is False,
                same_strength=_read_strength(query, card) in ("same", "part"),
                ingredients=tuple(
                    CandidateIngredient(i.name, i.strength, i.unit) for i in card.ingredients
                ),
                dosage_form_ar=card.dosage_form_ar,
                dosage_form_en=card.dosage_form_en,
            )
            for _, _, card, score in ranked[:limit]
        ]
