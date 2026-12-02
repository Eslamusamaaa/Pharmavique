"""Smart search: for what the name search cannot find (a need such as "medicine for acidity", a
foreign brand, a spelling too far from the registry's), a model works it out with tools.

The web (health sites) says which active ingredients are generally used for what was asked or what a
foreign brand contains; the registry is then searched by those ingredients. The model's own memory
is never a source. Our code keeps a product only when a tool really returned it, and a "web" product
only when its source page names the product's active ingredient. A name is reported as missing from
the registry only when it was searched and nothing good came back.
"""

from collections.abc import Sequence
from typing import Protocol

from pharmavique.search.application.ports import ProductFactsReader, ProductResolver, WebLookup
from pharmavique.search.contracts.queries import ProductSearch, SearchMatch, SearchQuery
from pharmavique.search.domain.smart import (
    Pick,
    ProductFacts,
    Resolution,
    SmartHit,
    SmartResult,
    WebSource,
)
from pharmavique.shared_kernel.market import Market
from pharmavique.shared_kernel.text import normalize_text

STRONG_SCORE = 0.8  # a name search whose best match reaches this found what was typed
NAMES_PER_CALL = 8
RESULTS_PER_NAME = 5
INGREDIENTS_PER_CALL = 6
PRODUCTS_PER_INGREDIENT = 15
INGREDIENT_POOL = 60  # name-search results read to find every product with an ingredient
PAGES_PER_LOOKUP = 5
# Salt and form words: "ZORVASTATIN CALCIUM" is the ingredient zorvastatin. A source or a search
# term only has to name the active part.
_SALT_WORDS = frozenset(
    [
        "acid",
        "sodium",
        "potassium",
        "calcium",
        "magnesium",
        "hydrochloride",
        "hcl",
        "hydrobromide",
        "sulfate",
        "sulphate",
        "maleate",
        "mesylate",
        "besylate",
        "besilate",
        "tartrate",
        "citrate",
        "phosphate",
        "succinate",
        "fumarate",
        "acetate",
        "monohydrate",
        "dihydrate",
        "trihydrate",
        "anhydrous",
        "hydrate",
        "bromide",
        "chloride",
        "nitrate",
        "propionate",
        "dipropionate",
        "valerate",
        "disodium",
        "as",
        "base",
    ]
)

# Metals in a salt can be the active part ("magnesium carbonate" is not "calcium carbonate"): when
# the asked ingredient names one, the product must name it too.
_METALS = frozenset(["sodium", "potassium", "calcium", "magnesium", "zinc", "iron", "aluminum"])


class Scored(Protocol):
    """A name-search result: a `SearchMatch`, or the API's hit built from one."""

    @property
    def score(self) -> float: ...

    @property
    def exact(self) -> bool: ...


def is_weak(matches: Sequence[Scored]) -> bool:
    """True when the name search did not find what was typed: nothing, or only look-alikes."""
    if not matches:
        return True
    if any(match.exact for match in matches):
        return False
    return max(match.score for match in matches) < STRONG_SCORE


def _alike(match: SearchMatch) -> float:
    return max((reason.score for reason in match.reasons), default=0.0)


def _ingredient_words(fact: ProductFacts) -> set[str]:
    return {w for i in fact.ingredients for w in normalize_text(i).split()}


def _active_words(text: str) -> set[str]:
    return {w for w in normalize_text(text).split() if len(w) >= 4 and w not in _SALT_WORDS}


class SearchTools:
    """Implements `SmartTools` over the name search, the catalog and the web, and records what
    every call returned."""

    def __init__(
        self,
        search: ProductSearch,
        facts: ProductFactsReader,
        web: WebLookup | None,
        market: Market,
    ) -> None:
        self._search = search
        self._facts = facts
        self._web = web
        self._market = market
        # register number -> its best score in any name search: a product only looks like a name
        # searched until one of them reaches STRONG_SCORE
        self.by_name: dict[str, float] = {}
        self.by_ingredient: dict[str, ProductFacts] = {}
        self.sources: dict[int, WebSource] = {}
        self.best_score: dict[str, float] = {}  # normalized name searched -> its best score

    async def _found(self, text: str, limit: int) -> list[tuple[ProductFacts, float]]:
        result = await self._search.search(SearchQuery(text, self._market, limit))
        facts = await self._facts.facts(self._market, [m.register_number for m in result.matches])
        by_number = {f.register_number: f for f in facts}
        # a match's own `score` only ranks one result list: how alike a name is, is in its reasons
        return [
            (by_number[m.register_number], 1.0 if m.exact else _alike(m))
            for m in result.matches
            if m.register_number in by_number
        ]

    async def search_names(self, names: list[str]) -> dict[str, list[tuple[ProductFacts, float]]]:
        answer: dict[str, list[tuple[ProductFacts, float]]] = {}
        for name in [n.strip() for n in names if isinstance(n, str) and n.strip()][:NAMES_PER_CALL]:
            found = await self._found(name, RESULTS_PER_NAME)
            key = normalize_text(name)
            best = max((score for _, score in found), default=0.0)
            self.best_score[key] = max(best, self.best_score.get(key, 0.0))
            for fact, score in found:
                number = fact.register_number
                self.by_name[number] = max(score, self.by_name.get(number, 0.0))
            answer[name] = found
        return answer

    async def products_with_ingredient(
        self, ingredients: list[str]
    ) -> dict[str, list[ProductFacts]]:
        answer: dict[str, list[ProductFacts]] = {}
        wanted = [i.strip() for i in ingredients if isinstance(i, str) and i.strip()]
        for ingredient in wanted[:INGREDIENTS_PER_CALL]:
            words = _active_words(ingredient)
            metals = {w for w in normalize_text(ingredient).split() if w in _METALS}
            if not words:
                answer[ingredient] = []
                continue
            found = await self._found(ingredient, INGREDIENT_POOL)
            # only products that really contain it: every active word of the asked ingredient
            # is in the product's ingredient names
            kept = [fact for fact, _ in found if words | metals <= _ingredient_words(fact)]
            kept.sort(key=lambda fact: len(fact.ingredients) > 1)  # stable: one-ingredient first
            kept = kept[:PRODUCTS_PER_INGREDIENT]
            for fact in kept:
                self.by_ingredient[fact.register_number] = fact
            answer[ingredient] = kept
        return answer

    async def web_lookup(self, query: str) -> list[WebSource]:
        if self._web is None or not query.strip():
            return []
        pages = await self._web.lookup(query.strip(), PAGES_PER_LOOKUP)
        numbered = []
        for page in pages:
            number = len(self.sources) + 1
            source = WebSource(
                number,
                str(page.get("title") or ""),
                str(page.get("url") or ""),
                str(page.get("snippet") or ""),
            )
            self.sources[number] = source
            numbered.append(source)
        return numbered


def _named_in(source: WebSource, fact: ProductFacts) -> str | None:
    """The product's ingredient the source names, or None."""
    text = set(normalize_text(f"{source.title} {source.snippet}").split())
    for ingredient in fact.ingredients:
        if _active_words(ingredient) & text:
            return ingredient
    return None


class SmartSearch:
    def __init__(
        self,
        search: ProductSearch,
        facts: ProductFactsReader,
        resolver: ProductResolver,
        web: WebLookup | None,
        market: Market = Market.SA,
    ) -> None:
        self._search = search
        self._facts = facts
        self._resolver = resolver
        self._web = web
        self._market = market

    async def resolve(self, query: str, limit: int) -> SmartResult:
        tools = SearchTools(self._search, self._facts, self._web, self._market)
        try:
            resolution = await self._resolver.resolve(query, tools)
        except Exception:
            # a model that fails or times out leaves the name search's own results
            return SmartResult((), (), (), failed=True)
        return _checked(resolution, tools, limit)


def _checked(resolution: Resolution, tools: SearchTools, limit: int) -> SmartResult:
    hits: list[SmartHit] = []
    seen: set[str] = set()
    for pick in resolution.picks:
        if len(hits) >= limit or pick.register_number in seen:
            continue
        hit = _kept(pick, tools)
        if hit is not None:
            hits.append(hit)
            seen.add(pick.register_number)
    used = sorted({h.source for h in hits if h.source is not None})
    missing = tuple(
        name
        for name in dict.fromkeys(resolution.not_in_registry)
        if normalize_text(name) in tools.best_score
        and tools.best_score[normalize_text(name)] < STRONG_SCORE
    )
    return SmartResult(tuple(hits), tuple(tools.sources[n] for n in used), missing)


def _kept(pick: Pick, tools: SearchTools) -> SmartHit | None:
    if pick.why == "name":
        if tools.by_name.get(pick.register_number, 0.0) < STRONG_SCORE:
            return None  # never returned, or only a look-alike of the names searched
        return SmartHit(pick.register_number, "name", None, None)
    if pick.why == "web":
        fact = tools.by_ingredient.get(pick.register_number)
        source = tools.sources.get(pick.source) if pick.source is not None else None
        if fact is None or source is None:
            return None
        ingredient = _named_in(source, fact)
        if ingredient is None:
            return None
        return SmartHit(pick.register_number, "web", ingredient, source.number)
    return None
