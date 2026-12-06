"""Search use cases on the in-memory index: no database, no catalog, no framework."""

from collections.abc import AsyncIterator, Sequence

import pytest

from pharmavique.search.application.handlers import RebuildIndexHandler, SearchProductsHandler
from pharmavique.search.contracts.queries import SearchQuery
from pharmavique.search.domain.documents import ProductKey, ProductToIndex, build_document
from pharmavique.search.infrastructure.memory import InMemorySearchIndex
from pharmavique.shared_kernel.market import Market


def product(
    number: str,
    name_en: str | None,
    name_ar: str | None = None,
    ingredients: tuple[str, ...] = (),
    withdrawn: bool = False,
) -> ProductToIndex:
    return ProductToIndex(
        key=ProductKey(Market.SA, number),
        trade_name_en=name_en,
        trade_name_ar=name_ar,
        ingredient_names=ingredients,
        marketing_company=None,
        withdrawn=withdrawn,
    )


async def index_of(*products: ProductToIndex) -> InMemorySearchIndex:
    index = InMemorySearchIndex()
    await index.upsert([build_document(p) for p in products])
    return index


def query(text: str, **overrides: object) -> SearchQuery:
    return SearchQuery(text=text, market=Market.SA, **overrides)  # type: ignore[arg-type]


CATALOG = (
    product("1-100", "PANADOL", "بانادول", ("PARACETAMOL",)),
    product("1-200", "PANTOLOC", "بانتولوك", ("PANTOPRAZOLE",)),
    product("1-300", "AUGMENTIN", "اوجمنتين", ("AMOXICILLIN", "CLAVULANIC ACID")),
    product("1-400", "OLD DRUG", None, ("ACMEDRONE",), withdrawn=True),
)


async def test_a_misspelled_name_still_finds_the_product_and_says_why() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    result = await handler.search(query("panadool"))

    top = result.matches[0]
    assert top.register_number == "1-100"
    assert [(r.signal, r.rank) for r in top.reasons] == [("mistyped", 1)]
    assert not top.exact


async def test_arabic_with_diacritics_and_letter_variants_finds_the_same_product() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    result = await handler.search(query("بَانَادُول"))

    assert result.matches[0].register_number == "1-100"


async def test_the_register_number_is_an_exact_match_and_comes_first() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    result = await handler.search(query(" 1-300 "))

    assert result.matches[0].register_number == "1-300"
    assert result.matches[0].exact
    assert result.matches[0].reasons[0].signal == "exact"


async def test_an_ingredient_name_finds_products_that_contain_it() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    result = await handler.search(query("amoxicillin"))

    assert result.matches[0].register_number == "1-300"


async def test_withdrawn_products_are_hidden_unless_asked_for() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    hidden = await handler.search(query("old drug"))
    shown = await handler.search(query("old drug", include_withdrawn=True))

    assert "1-400" not in [m.register_number for m in hidden.matches]
    assert shown.matches[0].register_number == "1-400"


async def test_text_that_resembles_nothing_returns_nothing() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    assert (await handler.search(query("zzzzqqqq"))).matches == ()
    assert (await handler.search(query("   "))).matches == ()


async def test_the_limit_cuts_the_list() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    result = await handler.search(query("pan", limit=1))

    assert len(result.matches) == 1


async def test_a_query_for_another_market_finds_nothing() -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    result = await handler.search(SearchQuery(text="panadol", market=Market.EG))

    assert result.matches == ()


@pytest.mark.parametrize("limit", [0, -3])
async def test_a_nonpositive_limit_is_refused(limit: int) -> None:
    handler = SearchProductsHandler(await index_of(*CATALOG))

    with pytest.raises(ValueError, match="limit"):
        await handler.search(query("panadol", limit=limit))


class PagedSource:
    def __init__(self, products: Sequence[ProductToIndex]) -> None:
        self.products = products
        self.page_sizes: list[int] = []

    async def pages(
        self, market: Market, page_size: int
    ) -> AsyncIterator[Sequence[ProductToIndex]]:
        self.page_sizes.append(page_size)
        for start in range(0, len(self.products), page_size):
            yield self.products[start : start + page_size]


async def test_rebuild_indexes_every_page_and_can_be_repeated() -> None:
    index = InMemorySearchIndex()
    source = PagedSource(CATALOG)
    rebuild = RebuildIndexHandler(source, index, page_size=3)

    first = await rebuild.rebuild(Market.SA)
    second = await rebuild.rebuild(Market.SA)

    assert first == second == len(CATALOG)
    assert source.page_sizes == [3, 3]
    assert len(index) == len(CATALOG)


async def test_a_misspelled_brand_finds_a_product_whose_registry_name_has_extra_words() -> None:
    catalog = (
        product("2-1", "GLUCOPHAGE 500 mg tablet", "جلوكوفاج 500 ملجم", ("METFORMIN",)),
        product("2-2", "GLUCOVANCE 2.5 mg/500 mg film-coated tablet", None, ("GLIBENCLAMIDE",)),
        product("2-3", "GLUCENTRA", None, ("SEMAGLUTIDE",)),
    )
    handler = SearchProductsHandler(await index_of(*catalog))

    result = await handler.search(query("glucofage"))

    assert result.matches[0].register_number == "2-1"


LONG_QUERY_CATALOG = (
    product("2-1", "PANADOL EXTRA TAB", "بانادول اكسترا", ("PARACETAMOL", "CAFFEINE")),
    product("2-2", "PANDA EXTRA CAPLETS", None, ("PARACETAMOL",)),
    product("2-3", "PANADREX MAX", None, ("DEXTROMETHORPHAN",)),
    product("2-4", "PANADOL 500 MG FILM COATED TABLET", None, ("PARACETAMOL",)),
)


async def test_a_name_followed_by_ingredients_and_strengths_still_finds_the_product() -> None:
    handler = SearchProductsHandler(await index_of(*LONG_QUERY_CATALOG))

    result = await handler.search(query("PANADOL EXTRA Paracetamol 500 mg + Caffeine 65 mg"))

    assert result.matches[0].register_number == "2-1"


async def test_a_name_with_a_form_word_finds_the_product() -> None:
    handler = SearchProductsHandler(await index_of(*LONG_QUERY_CATALOG))

    result = await handler.search(query("panadol extra film-coated tablets 24"))

    assert result.matches[0].register_number == "2-1"


async def test_the_shorter_readings_of_a_long_query_are_named_in_the_reasons() -> None:
    handler = SearchProductsHandler(await index_of(*LONG_QUERY_CATALOG))

    result = await handler.search(query("PANADOL EXTRA Paracetamol 500 mg + Caffeine 65 mg"))

    signals = {r.signal for r in result.matches[0].reasons}
    assert signals <= {"fuzzy_core", "fuzzy_lead"}


async def test_a_plain_query_gets_only_the_plain_signal() -> None:
    handler = SearchProductsHandler(await index_of(*LONG_QUERY_CATALOG))

    result = await handler.search(query("panadol extra"))

    assert result.matches[0].register_number == "2-1"
    assert {r.signal for r in result.matches[0].reasons} == {"fuzzy"}


GENERICS = (
    product("2-100", "HUMULIN R", "هيومولين ار", ("INSULIN HUMAN",)),
    product("2-200", "EUTHYROX 50", "يوثيروكس 50", ("LEVOTHYROXINE SODIUM",)),
    product("2-300", "ENSUTINE", "انسوتين", ("ENSULIZOLE",)),
)


async def test_an_arabic_generic_name_that_no_trade_name_contains_finds_its_products() -> None:
    handler = SearchProductsHandler(await index_of(*GENERICS))

    insulin = await handler.search(query("انسولين"))
    thyroxine = await handler.search(query("ليفوثيروكسين 50"))

    assert insulin.matches[0].register_number == "2-100"
    assert thyroxine.matches[0].register_number == "2-200"


async def test_a_name_with_a_joined_article_ranks_the_named_product_first() -> None:
    # "البروفين" is "بروفين" with the article: the product named بروفين comes before a look-alike
    # that happens to contain the article's letters ("آي-بروفين").
    handler = SearchProductsHandler(
        await index_of(
            product("2-100", "I-PROFEN 400MG", "آي-بروفين 400 ملجم", ("IBUPROFEN",)),
            product("2-200", "BRUFEN 400 MG TAB", "بروفين 400 ملجم", ("IBUPROFEN",)),
        )
    )

    for typed in ("البروفين", "للبروفين", "والبروفين"):
        result = await handler.search(query(typed))
        assert result.matches[0].register_number == "2-200", typed


TRANSLITERATED = (
    product("3-050", "PARAFON", "بارافون", ("CHLORZOXAZONE", "PARACETAMOL")),
    product("3-100", "PROF 600 MG TAB", "بروف 600 ملجم", ("IBUPROFEN",)),
    product("3-200", "BRUFEN 400 MG TAB", "بروفين 400 ملجم", ("IBUPROFEN",)),
    product("3-300", "PANADOL 500 mg film-coated tablet", "بانادول 500 ملجم", ("PARACETAMOL",)),
    product("3-400", "ZYRTEC 10MG F.C.TAB", "زيرتك 10 ملجم", ("CETIRIZINE",)),
    product("3-500", "AUGMENTIN 1 G TAB", "اوجمنتين 1 جم", ("AMOXICILLIN",)),
)


@pytest.mark.parametrize(
    ("typed", "number"),
    [("بروفن", "3-200"), ("بنادول", "3-300"), ("زيرتيك", "3-400"), ("للبروفن", "3-200")],
)
async def test_an_arabic_brand_typed_with_or_without_its_long_vowels_finds_the_product(
    typed: str, number: str
) -> None:
    # QA 2026-12-02: "بروفن" found PROF (0.57) before BRUFEN "بروفين" (0.44), and the smart search
    # then said BRUFEN was not in the registry
    handler = SearchProductsHandler(await index_of(*TRANSLITERATED))

    top = (await handler.search(query(typed))).matches[0]

    assert top.register_number == number
    assert 0.8 <= max(r.score for r in top.reasons) < 1.0  # found, but not as written


async def test_a_latin_query_gets_no_reading_without_long_vowels() -> None:
    handler = SearchProductsHandler(await index_of(*TRANSLITERATED))

    result = await handler.search(query("brufen"))

    assert {r.signal for r in result.matches[0].reasons} == {"fuzzy"}


async def test_a_name_with_the_same_letters_but_other_vowels_is_not_taken_for_the_one_typed() -> (
    None
):
    # "بارافون" (PARAFON) has the consonants of "بروفن" with other vowels: another name
    handler = SearchProductsHandler(await index_of(*TRANSLITERATED))

    result = await handler.search(query("بروفن"))

    parafon = [m for m in result.matches if m.register_number == "3-050"]
    assert not parafon or max(r.score for r in parafon[0].reasons) < 0.8


async def test_an_arabic_unit_spelling_is_not_taken_for_part_of_the_name() -> None:
    # QA 2026-12-02: a prescription line "بانادول ٥٠٠ ملغ" scored 0.74 on PANADOL: "ملغ" counted as
    # a name word ("ملجم" did not)
    handler = SearchProductsHandler(await index_of(*TRANSLITERATED))

    for typed in ("بانادول ٥٠٠ ملغ", "بانادول 500 مغ", "اوجمنتين ١ غم"):
        top = (await handler.search(query(typed))).matches[0]
        assert max(r.score for r in top.reasons) >= 0.9, typed


MISTYPED = (
    product("4-100", "CALCIUM FOLINATE", None, ("CALCIUM FOLINATE",)),
    product("4-200", "FOLICUM", None, ("FOLIC ACID",)),
    product("4-300", "EVIT", None, ("VITAMIN E",)),
    product("4-400", "EVITAR 0.1 GEL", None, ("TAZAROTENE",)),
    product("4-500", "ADOL", None, ("PARACETAMOL",)),
    product("4-600", "ADOL RECTAL", None, ("PARACETAMOL",)),
)


@pytest.mark.parametrize(
    ("typed", "number"),
    [("folcium", "4-200"), ("EVIATR", "4-400"), ("ADOL ERCTAL", "4-600"), ("folicm", "4-200")],
)
async def test_a_name_typed_with_a_slip_finds_the_product_before_names_sharing_more_letters(
    typed: str, number: str
) -> None:
    # evaluation 2026-12-03, root cause F: "FOLCIUM" scored 0.39 on CALCIUM FOLINATE and 0.33 on
    # FOLICUM, "EVIATR" 0.33 on EVIT and 0.27 on EVITAR
    handler = SearchProductsHandler(await index_of(*MISTYPED))

    top = (await handler.search(query(typed))).matches[0]

    assert top.register_number == number
    assert {r.signal for r in top.reasons} >= {"mistyped"}
    assert 0.8 <= max(r.score for r in top.reasons) < 0.9  # found, never confident on a scan


async def test_a_short_name_with_one_letter_changed_is_another_name() -> None:
    handler = SearchProductsHandler(await index_of(*MISTYPED))

    result = await handler.search(query("adal"))

    assert all(max(r.score for r in m.reasons) < 0.8 for m in result.matches)


async def test_a_slip_that_fits_two_names_is_found_for_neither() -> None:
    handler = SearchProductsHandler(
        await index_of(product("5-100", "LOWRAC", None), product("5-200", "LOWRAM", None))
    )

    result = await handler.search(query("lowrax"))

    assert all(max(r.score for r in m.reasons) < 0.8 for m in result.matches)
