"""Smart search: when the name search is weak, a model looks for what the person means. The web
names the active ingredients, the registry is searched by those ingredients, and our code keeps
only what the tools really returned and what the web source really says.

The drug names here are invented: nothing in the use case knows a medicine.
"""

from typing import Any

from pharmavique.search.application.smart import SearchTools, SmartSearch, is_weak
from pharmavique.search.contracts.queries import (
    MatchReason,
    SearchMatch,
    SearchQuery,
    SearchResult,
)
from pharmavique.search.domain.smart import Pick, ProductFacts, Resolution
from pharmavique.shared_kernel.market import Market


def match(register_number: str, score: float, exact: bool = False) -> SearchMatch:
    return SearchMatch(Market.SA, register_number, score, exact, (MatchReason("fuzzy", 1, score),))


PRODUCTS = {
    "r-brand": ProductFacts(
        "r-brand", "ZORVEX 20 MG TAB", "زورفكس", ("ZORVASTATIN CALCIUM",), "Tablet"
    ),
    "r-generic": ProductFacts(
        "r-generic", "ZORVA 10 MG", "زورفا", ("ZORVASTATIN CALCIUM",), "Tablet"
    ),
    "r-combo": ProductFacts(
        "r-combo", "ZORVA PLUS", "زورفا بلس", ("ZORVASTATIN CALCIUM", "EZETIMIBE"), "Tablet"
    ),
    "r-other": ProductFacts("r-other", "QUILAN 5 MG", "كويلان", ("QUILANOLOL",), "Tablet"),
}


class Search:
    """The quick name search: a product is found when every word of the query is in its names
    or ingredients."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search(self, query: SearchQuery) -> SearchResult:
        self.queries.append(query.text)
        words = query.text.lower().split()
        found = []
        for number, product in PRODUCTS.items():
            text = " ".join(
                [product.trade_name_en or "", product.trade_name_ar or "", *product.ingredients]
            ).lower()
            if words and all(word in text for word in words):
                found.append(match(number, 0.9))
        return SearchResult(tuple(found[: query.limit]))


class Cards:
    async def facts(self, market: Market, register_numbers: list[str]) -> list[ProductFacts]:
        return [PRODUCTS[n] for n in register_numbers if n in PRODUCTS]


class Web:
    def __init__(self, pages: list[dict[str, str]]) -> None:
        self.pages = pages
        self.queries: list[str] = []

    async def lookup(self, query: str, limit: int) -> list[dict[str, str]]:
        self.queries.append(query)
        return self.pages[:limit]


LIPID_PAGE = {
    "title": "High cholesterol medicines",
    "url": "https://health.example.gov/cholesterol",
    "snippet": "Statins such as zorvastatin lower cholesterol.",
}


class Resolver:
    """Plays a model: runs the given tool calls, then answers the given picks."""

    def __init__(self, calls: list[tuple[str, Any]], resolution: Resolution) -> None:
        self.calls = calls
        self.resolution = resolution
        self.results: list[Any] = []

    async def resolve(self, query: str, tools: SearchTools) -> Resolution:
        for name, argument in self.calls:
            self.results.append(await getattr(tools, name)(argument))
        return self.resolution


def smart(resolver: Any, web: Any = None) -> SmartSearch:
    return SmartSearch(Search(), Cards(), resolver, web)


def test_a_weak_or_empty_name_search_calls_for_the_smart_search() -> None:
    assert is_weak([])
    assert is_weak([match("a", 0.42), match("b", 0.4)])
    assert not is_weak([match("a", 0.9)])
    assert not is_weak([match("a", 0.1, exact=True)])


async def test_the_web_names_the_ingredient_and_the_registry_is_searched_by_it() -> None:
    resolver = Resolver(
        [
            ("web_lookup", "medicine for high cholesterol"),
            ("products_with_ingredient", ["zorvastatin"]),
        ],
        Resolution((Pick("r-brand", "web", 1), Pick("r-generic", "web", 1)), ()),
    )

    result = await smart(resolver, Web([LIPID_PAGE])).resolve("دواء الكوليسترول", 10)

    assert [h.register_number for h in result.hits] == ["r-brand", "r-generic"]
    assert all(h.why == "web" and h.source == 1 for h in result.hits)
    assert result.hits[0].ingredient == "ZORVASTATIN CALCIUM"
    assert [s.url for s in result.sources] == ["https://health.example.gov/cholesterol"]
    ingredient_results = resolver.results[1]
    # one-ingredient products before mixtures, and never a product without the ingredient
    assert [p.register_number for p in ingredient_results["zorvastatin"]] == [
        "r-brand",
        "r-generic",
        "r-combo",
    ]


async def test_a_web_pick_whose_source_does_not_name_its_ingredient_is_dropped() -> None:
    page = {"title": "Blood pressure", "url": "https://x.example.gov", "snippet": "Use quilanolol."}
    resolver = Resolver(
        [("web_lookup", "x"), ("products_with_ingredient", ["zorvastatin"])],
        Resolution((Pick("r-brand", "web", 1),), ()),
    )

    result = await smart(resolver, Web([page])).resolve("q", 10)

    assert result.hits == ()


async def test_a_product_no_tool_returned_or_an_unknown_source_is_dropped() -> None:
    resolver = Resolver(
        [("web_lookup", "x"), ("products_with_ingredient", ["zorvastatin"])],
        Resolution(
            (
                Pick("r-invented", "web", 1),
                Pick("r-other", "name", None),
                Pick("r-brand", "web", 7),
            ),
            (),
        ),
    )

    result = await smart(resolver, Web([LIPID_PAGE])).resolve("q", 10)

    assert result.hits == ()


async def test_a_name_pick_must_come_from_the_name_search() -> None:
    resolver = Resolver(
        [("search_names", ["kwilan", "quilan"])],
        Resolution((Pick("r-other", "name", None), Pick("r-other", "name", None)), ("kwilan",)),
    )

    result = await smart(resolver).resolve("كويلان", 10)

    assert [(h.register_number, h.why) for h in result.hits] == [("r-other", "name")]
    assert result.sources == ()
    # "kwilan" was searched and found nothing, so it may be reported as not in the registry
    assert result.not_in_registry == ("kwilan",)


async def test_a_name_pick_must_be_the_name_searched_not_a_look_alike() -> None:
    class LookAlikes:  # "zorvix" is not registered; ZORVA only looks like it
        async def search(self, query: SearchQuery) -> SearchResult:
            if query.text == "zorvix":
                return SearchResult((match("r-generic", 0.35), match("r-other", 0.3)))
            return SearchResult((match("r-brand", 0.95),))

    resolver: Any = Resolver(
        [("search_names", ["zorvix", "zorvex"])],
        Resolution((Pick("r-generic", "name", None), Pick("r-brand", "name", None)), ()),
    )

    result = await SmartSearch(LookAlikes(), Cards(), resolver, None).resolve("زورفكس", 10)

    assert [h.register_number for h in result.hits] == ["r-brand"]


async def test_a_name_is_reported_missing_only_when_it_was_searched_and_not_found() -> None:
    resolver = Resolver(
        [("search_names", ["quilan"])],
        Resolution((), ("quilan", "never-searched")),
    )

    result = await smart(resolver).resolve("q", 10)

    assert result.not_in_registry == ()


async def test_without_a_web_search_the_tool_says_so_and_nothing_is_invented() -> None:
    resolver = Resolver([("web_lookup", "x")], Resolution((Pick("r-brand", "web", 1),), ()))

    result = await smart(resolver, web=None).resolve("q", 10)

    assert resolver.results == [[]]
    assert result.hits == ()
    assert result.failed is False


async def test_a_failing_model_gives_an_empty_result_not_an_error() -> None:
    class Broken:
        async def resolve(self, query: str, tools: SearchTools) -> Resolution:
            raise RuntimeError("model down")

    result = await smart(Broken()).resolve("q", 10)

    assert result.hits == ()
    assert result.failed is True  # not "found nothing": the answer must not be kept as one


async def test_the_result_is_cut_to_the_limit() -> None:
    resolver = Resolver(
        [("web_lookup", "x"), ("products_with_ingredient", ["zorvastatin"])],
        Resolution(tuple(Pick(n, "web", 1) for n in ("r-brand", "r-generic", "r-combo")), ()),
    )

    result = await smart(resolver, Web([LIPID_PAGE])).resolve("q", 2)

    assert len(result.hits) == 2


async def test_a_metal_named_in_the_ingredient_must_be_in_the_product_too() -> None:
    PRODUCTS["r-ca"] = ProductFacts("r-ca", "CALCO", None, ("CALCIUM CARBONATE",), "Tablet")
    PRODUCTS["r-mg"] = ProductFacts("r-mg", "MAGNO", None, ("MAGNESIUM CARBONATE",), "Tablet")
    try:

        class Fuzzy:  # a fuzzy search returns look-alike ingredients too
            async def search(self, query: SearchQuery) -> SearchResult:
                return SearchResult(tuple(match(n, 0.6) for n in PRODUCTS))

        tools = SearchTools(Fuzzy(), Cards(), None, Market.SA)
        found = await tools.products_with_ingredient(["magnesium carbonate"])
    finally:
        del PRODUCTS["r-ca"], PRODUCTS["r-mg"]

    assert [p.register_number for p in found["magnesium carbonate"]] == ["r-mg"]


async def test_a_name_is_judged_by_how_alike_it_is_not_by_its_fused_rank_score() -> None:
    # QA 2026-12-02: the real name search gives each match a fused rank score (about 0.016) and its
    # similarity in the reasons; the fused score made every name look unfound, so name picks were
    # dropped and registered brands ("بروفن" for BRUFEN) were reported as not in the registry
    class Ranked:
        async def search(self, query: SearchQuery) -> SearchResult:
            reason = MatchReason("fuzzy", 1, 0.95)
            return SearchResult((SearchMatch(Market.SA, "r-brand", 0.016, False, (reason,)),))

    resolver: Any = Resolver(
        [("search_names", ["zorvex"])],
        Resolution((Pick("r-brand", "name", None),), ("zorvex",)),
    )

    result = await SmartSearch(Ranked(), Cards(), resolver, None).resolve("زورفكس", 10)

    assert [h.register_number for h in result.hits] == ["r-brand"]
    assert result.not_in_registry == ()
