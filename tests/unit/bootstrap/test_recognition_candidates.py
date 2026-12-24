"""Scan candidates: among products of one brand the strength and form read decide the order."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, ClassVar, cast

import pytest

from pharmavique.bootstrap.recognition_candidates import SearchCandidateFinder
from pharmavique.catalog.contracts.queries import IngredientDetail, ProductCard
from pharmavique.recognition.domain.scans import CandidateIngredient
from pharmavique.search.contracts.queries import MatchReason, SearchMatch, SearchResult
from pharmavique.shared_kernel.market import Market

# Real registry names; the search gives every product of the brand the same score.
NAMES = {
    "1": ("AUGMENTIN 228 MG-5ML Powder for oral suspension", "Powder for oral suspension"),
    "2": ("AUGMENTIN TAB 375 MG", "Tablet"),
    "3": ("AUGMENTIN 457MG-5ML SUSPENSION", "Powder for oral suspension"),
    "4": ("AUGMENTIN 625 MG TAB", "Tablet"),
    "5": ("AUGMENTIN 1 G TAB", "Tablet"),
    "6": ("AUGMENTIN 1 G VIAL POWDER FOR IV. INFUSION", "Powder for solution for injection"),
}


def card(number: str) -> ProductCard:
    name, form = NAMES[number]
    return ProductCard(
        market=Market.SA,
        register_number=number,
        trade_name_en=name,
        trade_name_ar=None,
        ingredient_names=("AMOXICILLIN", "CLAVULANIC ACID"),
        dosage_form_en=form,
        dosage_form_ar=None,
        marketing_company=None,
        manufacturers=(),
        atc_codes=(),
        listing_status="listed",
        authorization_status=None,
        marketing_status=None,
    )


class TiedSearch:
    async def search(self, query: Any) -> SearchResult:
        tie = (MatchReason("fuzzy_first", 1, 0.95),)
        matches = tuple(SearchMatch(Market.SA, n, 0.95, False, tie) for n in NAMES)
        return SearchResult(matches[: query.limit])


class Catalog:
    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(card(n) for n in register_numbers)


async def test_the_strength_and_form_read_put_that_product_first() -> None:
    finder = SearchCandidateFinder(TiedSearch(), cast(Any, Catalog()))

    one_gram = await finder.find("Augmentin 1 g tablets", 3)
    suspension = await finder.find("Augmentin 457 mg suspension", 3)

    assert one_gram[0].trade_name_en == "AUGMENTIN 1 G TAB"
    assert suspension[0].trade_name_en == "AUGMENTIN 457MG-5ML SUSPENSION"


class ScoredSearch(TiedSearch):
    """The vial scores a little higher on its name, as NEXIUM 40MG VIAL did against the tablet."""

    async def search(self, query: Any) -> SearchResult:
        result = await super().search(query)
        return SearchResult(
            tuple(
                SearchMatch(
                    m.market, m.register_number, 0.97, False, (MatchReason("fuzzy", 1, 0.97),)
                )
                if m.register_number == "6"
                else m
                for m in result.matches
            )
        )


async def test_a_form_read_outweighs_a_slightly_better_name_score() -> None:
    finder = SearchCandidateFinder(ScoredSearch(), cast(Any, Catalog()))

    found = await finder.find("Augmentin 1 g tablets", 3)

    assert found[0].trade_name_en == "AUGMENTIN 1 G TAB"


async def test_a_line_that_names_only_the_ingredient_marks_its_candidates() -> None:
    # QA 2026-12-02: a PROSTIN E2 box read as "Dinoprostone" was matched to PROPESS with confidence
    finder = SearchCandidateFinder(TiedSearch(), cast(Any, Catalog()))

    by_ingredient = await finder.find("Amoxicillin 1 g", 3)
    by_name = await finder.find("Augmentin 1 g", 3)
    misread = await finder.find("Augmentn 1 g", 3)

    assert all(candidate.by_ingredient for candidate in by_ingredient)
    assert not any(candidate.by_ingredient for candidate in by_name)
    assert not any(candidate.by_ingredient for candidate in misread)


class AmoxilSearch:
    """The plain name scores best on the 125 mg suspension; FORTE has a word that was not read."""

    async def search(self, query: Any) -> SearchResult:
        scores = {"125": 1.0, "250": 0.79}
        return SearchResult(
            tuple(
                SearchMatch(Market.SA, n, s, False, (MatchReason("fuzzy_core", 1, s),))
                for n, s in scores.items()
            )
        )


class AmoxilCatalog:
    NAMES: ClassVar[dict[str, str]] = {
        "125": "AMOXIL POWDER FOR ORAL SUSPENSION 125MG-5ML",
        "250": "AMOXIL POWDER FOR ORAL SUSPENSION FORTE 250MG-5ML",
    }

    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(
            replace(card("1"), register_number=n, trade_name_en=self.NAMES[n])
            for n in register_numbers
        )


async def test_the_strength_written_outweighs_a_better_name_and_a_shared_volume() -> None:
    # QA 2026-12-02: "Amoxil 250mg/5ml" gave the 125 mg/5 ml suspension first and confident: the
    # 5 ml both carry counted as the strength read
    finder = SearchCandidateFinder(AmoxilSearch(), cast(Any, AmoxilCatalog()))

    found = await finder.find("Amoxil 250mg/5ml", 2)

    assert [c.register_number for c in found] == ["250", "125"]
    assert [c.strength_differs for c in found] == [False, True]


async def test_a_line_without_a_strength_conflicts_with_no_product() -> None:
    finder = SearchCandidateFinder(AmoxilSearch(), cast(Any, AmoxilCatalog()))

    found = await finder.find("Amoxil suspension", 2)

    assert not any(c.strength_differs for c in found)


class FormSearch:
    """Records what was searched; every product of the brand scores as the scan saw them."""

    SCORES: ClassVar[dict[str, float]] = {
        "cap": 0.95,
        "forte": 0.79,
        "inj": 1.0,
        "evo": 1.0,
        "supp": 0.95,
        "tab": 0.95,
    }

    def __init__(self) -> None:
        self.texts: list[str] = []

    async def search(self, query: Any) -> SearchResult:
        self.texts.append(query.text)
        return SearchResult(
            tuple(
                SearchMatch(Market.SA, n, s, False, (MatchReason("fuzzy", 1, s),))
                for n, s in self.SCORES.items()
            )
        )


class FormCatalog:
    CARDS: ClassVar[dict[str, tuple[str, str]]] = {
        "cap": ("AMOXIL 250MG CAP.", "Capsule, hard"),
        "forte": (
            "AMOXIL POWDER FOR ORAL SUSPENSION FORTE 250MG-5ML",
            "Powder for oral suspension",
        ),
        "inj": ("VENTOLIN 0.5MG/ML INJ", "Solution for injection"),
        "evo": ("VENTOLIN EVOHALER", "Pressurised inhalation, suspension"),
        "supp": ("VOLTAREN 50 MG. SUPP.", "Suppository"),
        "tab": ("VOLTAREN 50 MG TAB", "Gastro-resistant tablet"),
    }

    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(
            replace(
                card("1"),
                register_number=n,
                trade_name_en=self.CARDS[n][0],
                dosage_form_en=self.CARDS[n][1],
            )
            for n in register_numbers
        )


async def test_a_strength_per_volume_is_a_liquid_and_another_form_is_marked() -> None:
    # QA 2026-12-02: "Amoxil 250mg/5ml" gave the 250 mg capsule first, as confident
    finder = SearchCandidateFinder(FormSearch(), cast(Any, FormCatalog()))

    found = await finder.find("Amoxil 250mg/5ml", 4)

    assert found[0].register_number == "forte"
    assert {c.register_number: c.form_differs for c in found}["cap"]


async def test_the_product_whose_name_was_read_comes_before_a_similar_name() -> None:
    # ZIMAX has the strength too, and its registered name is shorter than Zithromax's
    registry = RealAnswers()

    found = await SearchCandidateFinder(registry, cast(Any, registry)).find(
        "Zithromax 200 mg/5 ml", 4
    )

    assert found[0].register_number == "zithromax-200"


async def test_a_strength_per_volume_does_not_make_an_injection_another_form() -> None:
    # 79 of 600 products, all of them given by injection, were marked as another form (2026-12-24)
    registry = RealAnswers()

    found = await SearchCandidateFinder(registry, cast(Any, registry)).find(
        "Clexane 40 mg/0.4 ml", 3
    )

    assert found[0].register_number == "clexane-40"
    assert not any(c.form_differs for c in found)


async def test_two_strengths_read_are_not_a_product_of_one_ingredient() -> None:
    # "80/12.5 mg" holds the 80 of DIOSTAR 80 mg, which one press would have taken: the product
    # with the diuretic has a longer name, and only its strength was read
    registry = RealAnswers()

    found = await SearchCandidateFinder(registry, cast(Any, registry)).find("Diostar 80/12.5 mg", 3)

    assert found[0].register_number == "diostar-plus"
    assert {c.register_number for c in found if c.strength_differs} == {"diostar-80", "diostar-160"}


@pytest.mark.parametrize(
    ("read", "product"),
    [
        # the strength is read once in the name and once beside it, as a box prints it; the hours a
        # patch lasts are not a second strength
        ("Neupro 4 mg/24 hrs 4 mg", "neupro-4"),
        ("Exelon 9.5 mg/24h 9.5 mg", "exelon-9.5"),
        # a pack of two strengths of one ingredient, as its registered name writes them
        ("Plegridy 63-94 mcg 63 mcg", "plegridy-start"),
    ],
)
async def test_two_numbers_are_not_always_two_ingredients(read: str, product: str) -> None:
    registry = RealAnswers()

    found = await SearchCandidateFinder(registry, cast(Any, registry)).find(read, 3)

    assert found[0].register_number == product
    assert [c.register_number for c in found if not c.strength_differs] == [product]


async def test_the_form_read_is_compared_but_never_searched() -> None:
    # QA 2026-12-02: "Ventolin inh" on a prescription gave the injection first, as confident
    search = FormSearch()
    finder = SearchCandidateFinder(search, cast(Any, FormCatalog()))

    found = await finder.find("Ventolin inhaler", 4)

    assert search.texts == ["Ventolin"]
    by_number = {c.register_number: c for c in found}
    assert found[0].register_number == "evo"
    assert by_number["inj"].form_differs
    assert not by_number["evo"].form_differs


async def test_a_name_made_only_of_a_form_word_is_still_searched_whole() -> None:
    search = FormSearch()
    finder = SearchCandidateFinder(search, cast(Any, FormCatalog()))

    await finder.find("INH 300 mg", 2)

    assert search.texts == ["INH 300 mg"]


async def test_without_a_form_read_no_product_is_marked() -> None:
    finder = SearchCandidateFinder(FormSearch(), cast(Any, FormCatalog()))

    found = await finder.find("Ventolin", 4)

    assert not any(c.form_differs for c in found)


async def test_a_suppository_is_another_form_than_a_tablet() -> None:
    finder = SearchCandidateFinder(FormSearch(), cast(Any, FormCatalog()))

    found = {c.register_number: c for c in await finder.find("Voltaren 50 mg tablet", 6)}

    assert found["supp"].form_differs
    assert not found["tab"].form_differs


# Real SFDA products the box scan confused (scan evaluation of 2026-12-06): the English name, the
# Arabic name as SFDA wrote it, and each ingredient's strength from the details page.
BRAND_TWINS: dict[str, tuple[str, str | None, tuple[tuple[str, str, str], ...]]] = {
    "108-119-01": ("TAKEPRON 15MG CAP.", "تاكيبرون 30 ملجم", (("LANSOPRAZOLE", "15", "mg"),)),
    "86-119-97": ("TAKEPRON 30MG CAPS", "تاكيبرون 15 ملجم", (("LANSOPRAZOLE", "30", "mg"),)),
    "3012246503": (
        "UNASYN 500:250MG VIAL",
        None,
        (("AMPICILLIN", "250", "mg"), ("SULBACTAM", "125", "mg")),
    ),
    "3012246504": (
        "UNASYN 1000:500MG VIAL",
        None,
        (("AMPICILLIN", "1000", "mg"), ("SULBACTAM", "500", "mg")),
    ),
    "42-972-19": (
        "VIDONORM 5MG/4MG TABLET",
        None,
        (("AMLODIPINE BESILATE", "5", "mg"), ("PERINDOPRIL ARGININE", "4", "mg")),
    ),
    "43-972-19": (
        "VIDONORM 5MG/8MG TABLET",
        None,
        (("AMLODIPINE BESILATE", "5", "mg"), ("PERINDOPRIL ARGININE", "8", "mg")),
    ),
    "1510246043": ("Remox", "ريموكس", (("AMOXICILLIN", "250", "mg"),)),
    "0801256551": ("Remox", "ريموكس", (("AMOXICILLIN", "500", "mg"),)),
    "0402256820": (
        "CLAVODAR 1GM F.C. TABLETS",
        None,
        (("AMOXICILLIN", "875", "mg"), ("CLAVULANIC ACID", "125", "mg")),
    ),
    "0801256563": (
        "CLAVODAR 625GM FILM COATED TABLET",
        None,
        (("AMOXICILLIN", "500", "mg"), ("CLAVULANIC ACID", "125", "mg")),
    ),
    # SFDA writes micrograms as "µg", as a part of a mg, and in names as "MICROGM"
    "3010258524": ("EUTHYROX", "إثيروكس", (("LEVOTHYROXINE SODIUM", "0.05", "mg"),)),
    "3010258522": ("EUTHYROX", "إثيروكس", (("LEVOTHYROXINE SODIUM", "0.1", "mg"),)),
    "1609260527": ("ONE-ALPHA CAPS 1.0 MICROGM", None, (("ALFACALCIDOL", "1", "µg"),)),
    "1609260528": ("ONE-ALPHA CAPS 0.25 MICROGM", None, (("ALFACALCIDOL", "0.25", "µg"),)),
    "0603233326": (
        "SERETIDE EVOHALER",
        None,
        (("FLUTICASONE PROPIONATE", "250", "µg"), ("SALMETEROL", "25", "µg")),
    ),
    "0603233327": (
        "SERETIDE EVOHALER",
        None,
        (("FLUTICASONE PROPIONATE", "125", "µg"), ("SALMETEROL", "25", "µg")),
    ),
    "0509245867": ("D-Seul 10000 SOFT GELATIN CAPSULE", None, (("COLECALCIFEROL", "10000", "IU"),)),
    "0509245868": ("D-Seul 50000 SOFT GELATIN CAPSULE", None, (("COLECALCIFEROL", "50000", "IU"),)),
    "110-124-18": ("DIVAD 5000 I.U CAPSULE", None, (("CHOLECALCIFEROL", "5000", "IU/U"),)),
    "1409234214": ("DIVAD 10000 I.U Capsule", None, (("COLECALCIFEROL", "10000", "IU"),)),
    "0605269604": ("GLUCOPHAGE 500 mg tablet", None, (("METFORMIN HYDROCHLORIDE", "500", "mg"),)),
    "2004269461": ("GLUCOPHAGE 1 g tablet", None, (("METFORMIN HYDROCHLORIDE", "1000", "mg"),)),
    # a liquid's strength per ml, beside the total that its name gives
    "2009211068": ("CEFIX 200MG CAPSULES", None, (("CEFIXIME", "200", "mg"),)),
    "1011211296": ("CEFIX 100MG-5ML SUSPENSION", None, (("CEFIXIME", "20", "mg/ml"),)),
    "0101244649": ("FORTEO 20 MCG per 80MCL", None, (("TERIPARATIDE", "250", "µ/ml"),)),
    "2301221622": ("Pulmirema 1 mg", None, (("BUDESONIDE", "0.5", "mg/ml"),)),
    "2301221623": ("Pulmirema 0.5 mg", None, (("BUDESONIDE", "0.25", "mg/ml"),)),
    # two ingredients of the same amount
    "0408260221": (
        "CADUET 10-10",
        None,
        (("ATORVASTATIN CALCIUM", "10", "mg"), ("AMLODIPINE BESILATE", "10", "mg")),
    ),
    "0408260222": (
        "CADUET 10-20",
        None,
        (("ATORVASTATIN CALCIUM", "20", "mg"), ("AMLODIPINE BESILATE", "10", "mg")),
    ),
    "7-597-09": (
        "COVERAM 5MG-5MG TABLETS",
        None,
        (("AMLODIPINE BESILATE", "5", "mg"), ("PERINDOPRIL ARGININE", "5", "mg")),
    ),
    "9-597-09": (
        "COVERAM 10MG-5MG TABLETS",
        None,
        (("AMLODIPINE BESILATE", "5", "mg"), ("PERINDOPRIL ARGININE", "10", "mg")),
    ),
    # a letter and a number that are part of the name
    "1604257234": ("Sola D3", None, (("CHOLECALCIFEROL", "5000", "IU"),)),
    "1604257233": ("Sola D3", None, (("CHOLECALCIFEROL", "50000", "IU"),)),
    "2411222931": (
        "PROSTIN E2 1MG VAGINAL GEL IN APPLICATOR",
        None,
        (("DINOPROSTONE", "1", "mg"),),
    ),
    "2411222933": (
        "PROSTIN E2 2MG VAGINAL GEL IN APPLICATOR",
        None,
        (("DINOPROSTONE", "2", "mg"),),
    ),
    # syringes that hold the same per ml, and a suspension whose name has no strength
    "23-883-19": (
        "CLEXANE 40MG\\0.4ML PREFILLED SYRINGE",
        None,
        (("ENOXAPARIN SODIUM", "4000", "mg"),),
    ),
    "2111246319": (
        "CLEXANE 80MG\\0.8ML PREFILLED SYRINGE",
        None,
        (("ENOXAPARIN SODIUM", "8000", "mg"),),
    ),
    "2108234010": (
        "BINOCRIT 1000 I.U/0.5 ml Solution For Injection",
        None,
        (("EPOETIN ALFA", "1000", "IU"),),
    ),
    "2108234015": (
        "BINOCRIT 2000 I.U/1.0 ml Solution For Injection",
        None,
        (("EPOETIN ALFA", "2000", "IU"),),
    ),
    "1910234361": ("PROFINAL Pediatric Suspension", None, (("IBUPROFEN", "20", "mg/ml"),)),
    "1311222897": ("PROFINAL 400 mg film-coated tablets", None, (("IBUPROFEN", "400", "mg"),)),
    # and two that state per ml what is in 5 ml
    "0809211024": (
        "AUGMENTIN 228 MG-5ML Powder for oral suspension",
        None,
        (("AMOXICILLIN", "200", "mg/ml"), ("CLAVULANIC ACID", "28.5", "mg/ml")),
    ),
    "0809211026": (
        "AUGMENTIN 457MG-5ML SUSPENSION",
        None,
        (("AMOXICILLIN", "400", "mg/ml"), ("CLAVULANIC ACID", "57", "mg/ml")),
    ),
}


class TwinSearch:
    """Every product of the brand ties on its name, the wrong strength listed first."""

    def __init__(self, numbers: Sequence[str]) -> None:
        self._numbers = numbers

    async def search(self, query: Any) -> SearchResult:
        tie = (MatchReason("fuzzy_first", 1, 0.95),)
        return SearchResult(
            tuple(SearchMatch(Market.SA, n, 0.95, False, tie) for n in self._numbers)
        )


class TwinCatalog:
    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        cards = []
        for n in register_numbers:
            en, ar, ingredients = BRAND_TWINS[n]
            cards.append(
                replace(
                    card("1"),
                    register_number=n,
                    trade_name_en=en,
                    trade_name_ar=ar,
                    dosage_form_en=None,
                    ingredient_names=tuple(name for name, _, _ in ingredients),
                    ingredients=tuple(IngredientDetail(*line) for line in ingredients),
                )
            )
        return tuple(cards)


async def twins(query: str, wrong: str, right: str) -> list[str]:
    finder = SearchCandidateFinder(TwinSearch([wrong, right]), cast(Any, TwinCatalog()))
    found = await finder.find(query, 2)
    assert [c.strength_differs for c in found] == [False, True], query
    return [c.register_number for c in found]


async def test_a_combination_needs_every_strength_not_one_shared_number() -> None:
    # "5/8" shares the 5 with "5/4", and "1000:500" shares the 500 with "500:250"
    assert await twins("VIDONORM 5MG/8MG", "42-972-19", "43-972-19") == ["43-972-19", "42-972-19"]
    assert await twins("UNASYN 1000:500MG", "3012246503", "3012246504") == [
        "3012246504",
        "3012246503",
    ]


async def test_a_combination_of_two_equal_amounts_is_not_one_that_has_only_one_of_them() -> None:
    # "10/10" was read as 10 alone, which "10-20" has too
    ten, twenty = "0408260221", "0408260222"
    assert await twins("Caduet 10/10 mg", twenty, ten) == [ten, twenty]
    assert await twins("Caduet 10 mg/20 mg", ten, twenty) == [twenty, ten]
    assert await twins("Coveram 5mg/5mg", "9-597-09", "7-597-09") == ["7-597-09", "9-597-09"]


async def test_the_english_name_wins_over_an_arabic_name_with_another_strength() -> None:
    # SFDA swapped the Arabic names of the two TAKEPRON capsules
    found = await twins("TAKEPRON 30 mg Gastro-resistant Hard Capsules", "108-119-01", "86-119-97")

    assert found == ["86-119-97", "108-119-01"]


async def test_the_ingredient_strength_tells_apart_products_whose_names_carry_none() -> None:
    assert await twins("Remox® 500", "1510246043", "0801256551") == ["0801256551", "1510246043"]


async def test_a_total_written_on_the_box_matches_the_sum_of_the_ingredients() -> None:
    # "Clavodar 1g" is 875 mg plus 125 mg; the 625 is 500 plus 125
    assert await twins("Clavodar 1g", "0801256563", "0402256820") == ["0402256820", "0801256563"]


@pytest.mark.parametrize(
    ("written", "wrong", "right"),
    [
        ("Cefix 20 mg/ml", "2009211068", "1011211296"),
        ("Cefix 100 mg/5 ml", "2009211068", "1011211296"),
        ("Forteo 250 micrograms/ml", "2009211068", "0101244649"),
        ("Profinal 100 mg/5 ml", "1311222897", "1910234361"),
        ("Augmentin 228 mg/5 ml", "0809211026", "0809211024"),
        ("Augmentin 457 mg/5 ml", "0809211024", "0809211026"),
    ],
)
async def test_a_strength_per_ml_is_the_product_that_names_its_total(
    written: str, wrong: str, right: str
) -> None:
    # 411 products would have been called another strength with their own strength on the box
    assert await twins(written, wrong, right) == [right, wrong]


@pytest.mark.parametrize(
    ("written", "wrong", "right"),
    [
        ("Sola D3 50,000 IU", "1604257234", "1604257233"),
        ("Sola D-3 5000 IU", "1604257233", "1604257234"),
        ("Prostin E2 2 mg", "2411222931", "2411222933"),
    ],
)
async def test_the_number_of_a_name_is_no_strength(written: str, wrong: str, right: str) -> None:
    # the 3 of "D3" was read as an amount that every product of that name has
    assert await twins(written, wrong, right) == [right, wrong]


@pytest.mark.parametrize(
    ("written", "wrong", "right"),
    [
        ("Clexane 80 mg/0.8 ml", "23-883-19", "2111246319"),
        ("Clexane 40mg/0.4ml", "2111246319", "23-883-19"),
        ("Binocrit 1000 IU/0.5 ml", "2108234015", "2108234010"),
        ("Binocrit 2,000 IU/1 ml", "2108234010", "2108234015"),
    ],
)
async def test_syringes_that_hold_the_same_per_ml_are_told_apart_by_the_whole_amount(
    written: str, wrong: str, right: str
) -> None:
    assert await twins(written, wrong, right) == [right, wrong]


@pytest.mark.parametrize(
    ("written", "wrong", "right"),
    [
        ("D-Seul 50,000 IU", "0509245867", "0509245868"),
        ("D-Seul 50 000 I.U.", "0509245867", "0509245868"),
        ("D-Seul 10,000 IU", "0509245868", "0509245867"),
        ("Divad 5,000 IU", "1409234214", "110-124-18"),
        ("Glucophage 1,000 mg", "0605269604", "2004269461"),
    ],
)
async def test_a_strength_in_thousands_finds_its_product_however_it_is_written(
    written: str, wrong: str, right: str
) -> None:
    # 250 of the 283 products of 1,000 units or more were called another strength (2026-12-24)
    assert await twins(written, wrong, right) == [right, wrong]


async def test_a_strength_per_ml_leaves_the_product_whose_name_has_that_number_too() -> None:
    # "Pulmirema 0.5 mg" holds 0.25 mg/ml and "Pulmirema 1 mg" 0.5 mg/ml: a person must choose
    numbers = ["2301221623", "2301221622"]
    found = await SearchCandidateFinder(TwinSearch(numbers), cast(Any, TwinCatalog())).find(
        "Pulmirema 0.5 mg/ml", 2
    )

    assert [(c.strength_differs, c.same_strength) for c in found] == [(False, True)] * 2


@pytest.mark.parametrize(
    ("written", "wrong", "right"),
    [
        ("Euthyrox 50 \u00b5g", "3010258522", "3010258524"),  # the micro sign
        ("Euthyrox 50 \u03bcg", "3010258522", "3010258524"),  # the Greek letter
        ("Euthyrox 50 mcg", "3010258522", "3010258524"),
        ("Euthyrox 0.05 mg", "3010258522", "3010258524"),
        ("Euthyrox 50", "3010258522", "3010258524"),  # how doctors write it
        ("One-Alpha 0,25 \u00b5g", "1609260527", "1609260528"),
        ("One-Alpha 0.25 mcg", "1609260527", "1609260528"),
        ("Seretide 125 Evohaler", "0603233326", "0603233327"),  # one of its two amounts
        ("Seretide 25/125 mcg Evohaler", "0603233326", "0603233327"),
    ],
)
async def test_a_strength_in_micrograms_finds_its_product_however_it_is_written(
    written: str, wrong: str, right: str
) -> None:
    assert await twins(written, wrong, right) == [right, wrong]


async def test_a_unit_that_was_read_is_never_taken_for_another() -> None:
    finder = SearchCandidateFinder(
        TwinSearch(["3010258522", "3010258524"]), cast(Any, TwinCatalog())
    )

    assert all(c.strength_differs for c in await finder.find("Euthyrox 50 mg", 2))


async def test_a_gram_written_without_its_unit_is_still_a_gram() -> None:
    assert await twins("Clavodar 1", "0801256563", "0402256820") == ["0402256820", "0801256563"]


async def test_products_that_share_a_name_come_with_what_tells_them_apart() -> None:
    # six listed products are called ZOVIRAX: without its strength and form no one can choose one
    def zovirax(number: str, strength: str, unit: str, form: tuple[str, str]) -> ProductCard:
        return replace(
            card("1"),
            register_number=number,
            trade_name_en="ZOVIRAX",
            trade_name_ar="زوفيراكس",
            ingredients=(IngredientDetail("ACICLOVIR", strength, unit),),
            dosage_form_en=form[0],
            dosage_form_ar=form[1],
        )

    cards = {
        "t": zovirax("t", "400", "mg", ("Tablet", "قرص")),
        "c": zovirax("c", "5", "%", ("Cream", "كريم")),
    }

    class Shelf:
        async def search(self, query: Any) -> SearchResult:
            tie = (MatchReason("fuzzy_first", 1, 1.0),)
            return SearchResult(
                tuple(SearchMatch(Market.SA, number, 1.0, False, tie) for number in cards)
            )

        async def get_cards(
            self, market: Market, register_numbers: Sequence[str]
        ) -> tuple[ProductCard, ...]:
            return tuple(cards[number] for number in register_numbers)

    found = await SearchCandidateFinder(Shelf(), cast(Any, Shelf())).find("Zovirax", 3)

    assert [
        (c.trade_name_en, c.dosage_form_ar, c.dosage_form_en, c.ingredients) for c in found
    ] == [
        ("ZOVIRAX", "قرص", "Tablet", (CandidateIngredient("ACICLOVIR", "400", "mg"),)),
        ("ZOVIRAX", "كريم", "Cream", (CandidateIngredient("ACICLOVIR", "5", "%"),)),
    ]


async def test_a_candidate_says_whether_it_has_the_strength_that_was_written() -> None:
    finder = SearchCandidateFinder(TiedSearch(), cast(Any, Catalog()))

    found = {c.trade_name_en: c.same_strength for c in await finder.find("Augmentin 625", 6)}
    without = await finder.find("Augmentin", 6)

    assert [name for name, same in found.items() if same] == ["AUGMENTIN 625 MG TAB"]
    assert not any(c.same_strength for c in without)  # nothing was written to compare


class RealAnswers:
    """What the search answered on 2026-12-24 for each of these texts, and the products."""

    ANSWERS: ClassVar[dict[str, dict[str, float]]] = {
        "Crestor Rosuvastatin 10 mg": {"crevast": 0.53, "emiros": 0.53},
        "Crestor 10 mg": {"crestor": 0.95, "cresemba": 0.32},
        "Brufen Paracetamol": {"adol": 0.55, "brufen": 0.5},
        "Brufen": {"brufen": 1.0},
        "Penetro orodispersible": {"arpenia": 0.53, "melts": 0.5, "swallowed": 0.5},
        "Penetro": {"melts": 1.0, "swallowed": 1.0},
        "Defonex Aqueous Nasal Spray": {"defonex": 0.62, "avocom": 0.53},
        "Defonex": {"defonex": 0.57},
        "Avocom Aqueous Nasal Spray": {"avocom": 0.95, "avocom-skin": 0.5},
        "Avocom": {"avocom": 0.51, "avocom-skin": 1.0},
        "Dawaa Health": {"glycerin": 0.59, "tretinoin": 0.57},
        "Olfen 50 mg": {"olfen-gel": 0.95, "olfen-50": 0.75},
        "Engerix-B": {"engerix": 1.0, "engerix-b10": 0.77},
        "Kesimpta for in pre-filled pen": {"kesimpta": 0.68},
        "Kesimpta": {"kesimpta": 1.0},
        "Zithromax 200 mg/5 ml": {
            "zithromax-250": 0.95,
            "zithromax-iv": 0.95,
            "zimax": 0.54,
            "zithromax-200": 0.5,
        },
        "Clexane 40 mg/0.4 ml": {"clexane-40": 0.51, "coguperin": 0.39, "clexane-80": 0.37},
        "Diostar 80/12.5 mg": {"diostar-80": 0.95, "diostar-160": 0.95, "diostar-plus": 0.58},
        "Neupro 4 mg/24 hrs 4 mg": {"neupro-4": 0.49, "neupro-8": 0.41},
        "Exelon 9.5 mg/24h 9.5 mg": {"exelon-3": 0.74, "exelon-9.5": 0.49, "exelon-4.6": 0.35},
        "Plegridy 63-94 mcg 63 mcg": {"plegridy-125": 0.95, "plegridy-start": 0.95},
    }
    PRODUCTS: ClassVar[dict[str, tuple[str, str, str]]] = {
        "crevast": ("CREVAST 10 mg film-coated tablet", "Film-coated tablet", "ROSUVASTATIN"),
        "emiros": ("Emiros", "Film-coated tablet", "ROSUVASTATIN"),
        "crestor": ("CRESTOR 10 MG FILM COATED TABLETS", "Film-coated tablet", "ROSUVASTATIN"),
        "cresemba": ("CRESEMBA 100MG CAPSULE", "Capsule, hard", "ISAVUCONAZONIUM SULFATE"),
        "adol": ("ADOL 500 MG CAPLET", "Tablet", "PARACETAMOL"),
        "brufen": ("BRUFEN 400MG TAB", "Film-coated tablet", "IBUPROFEN"),
        "arpenia": ("ARPENIA 10 mg TABLET", "Orodispersible tablet", "ARIPIPRAZOLE"),
        "melts": ("Penetro", "Orodispersible tablet", "VARDENAFIL"),
        "swallowed": ("Penetro", "Tablet", "VARDENAFIL"),
        "defonex": ("DEFONEX 0.05% NASAL SPRAY", "Nasal spray", "MOMETASONE FUROATE"),
        "avocom": (
            "AVOCOM 0.05% AQUEOUS NASAL SPRAY",
            "Nasal spray, suspension",
            "MOMETASONE FUROATE",
        ),
        "avocom-skin": ("AVOCOM", "Ointment", "MOMETASONE FUROATE"),
        "glycerin": ("Dawaa Health Glycerin", "Suppository", "GLYCERIN"),
        "tretinoin": ("Tretinoin Dawaa Health", "Cream", "TRETINOIN"),
        "olfen-gel": ("OLFEN", "Gel", "DICLOFENAC SODIUM"),
        "olfen-50": ("OLFEN-50", "Film-coated tablet", "DICLOFENAC SODIUM"),
        "kesimpta": ("Kesimpta", "Solution for injection in pre-filled pen", "OFATUMUMAB"),
        "engerix": ("ENGERIX-B", "Suspension for injection", "HEPATITIS B SURFACE ANTIGEN"),
        "engerix-b10": ("Engerix-B10", "Suspension for injection", "HEPATITIS B SURFACE ANTIGEN"),
        "zithromax-250": ("ZITHROMAX 250MG CAPS", "Capsule", "AZITHROMYCIN"),
        "zithromax-iv": (
            "ZITHROMAX 500 MG POWDER FOR IV INFUSION",
            "Powder for solution for infusion",
            "AZITHROMYCIN",
        ),
        "zithromax-200": (
            "ZITHROMAX 200MG-5ML SUSP.AFTER RECONSTIT",
            "Powder for oral suspension",
            "AZITHROMYCIN",
        ),
        "zimax": ("ZIMAX 200MG\\5ML SUSP", "Suspension", "AZITHROMYCIN"),
        "clexane-40": (
            "CLEXANE 40MG\\0.4ML PREFILLED SYRINGE",
            "Solution for injection",
            "ENOXAPARIN SODIUM",
        ),
        "clexane-80": (
            "CLEXANE 80MG\\0.8ML PREFILLED SYRINGE",
            "Solution for injection",
            "ENOXAPARIN SODIUM",
        ),
        "coguperin": ("Coguperin 40 mg per 0.4 ml", "Solution for injection", "ENOXAPARIN SODIUM"),
        "diostar-80": ("DIOSTAR 80 mg film-coated tablet", "Film-coated tablet", "VALSARTAN"),
        "diostar-160": ("DIOSTAR 160 mg film-coated tablet", "Film-coated tablet", "VALSARTAN"),
        "diostar-plus": ("DIOSTAR PLUS", "Film-coated tablet", "VALSARTAN"),
        "neupro-4": ("NEUPRO 4 MG/24 HRS TRANSDERMAL PATCHES", "Transdermal patch", "ROTIGOTINE"),
        "neupro-8": ("NEUPRO 8 mg/24 hrs Transdermal Patches", "Transdermal patch", "ROTIGOTINE"),
        "exelon-3": ("EXELON 3 mg capsule", "Capsule", "RIVASTIGMINE"),
        "exelon-9.5": (
            "EXELON 9.5MG-24H TRANSDERMAL PATCHES",
            "Transdermal patch",
            "RIVASTIGMINE",
        ),
        "exelon-4.6": (
            "EXELON 4.6MG-24H TRANSDERMAL PATCHES",
            "Transdermal patch",
            "RIVASTIGMINE",
        ),
        "plegridy-125": (
            "PLEGRIDY 125 mcg solution for injection",
            "Solution for injection in pre-filled pen",
            "PEGINTERFERON BETA-1A",
        ),
        "plegridy-start": (
            "PLEGRIDY 63-94 mcg solution for injection",
            "Solution for injection in pre-filled pen",
            "PEGINTERFERON BETA-1A",
        ),
    }
    # the ingredients of those above where they matter, as SFDA states them
    DETAILS: ClassVar[dict[str, tuple[tuple[str, str, str], ...]]] = {
        "diostar-80": (("VALSARTAN", "80", "mg"),),
        "diostar-160": (("VALSARTAN", "160", "mg"),),
        "diostar-plus": (("VALSARTAN", "80", "mg"), ("HYDROCHLOROTHIAZIDE", "12.5", "mg")),
        "neupro-4": (("ROTIGOTINE", "4", "mg"),),
        "neupro-8": (("ROTIGOTINE", "8", "mg"),),
        "exelon-3": (("RIVASTIGMINE", "3", "mg"),),
        "exelon-9.5": (("RIVASTIGMINE", "9.5", "mg"),),
        "exelon-4.6": (("RIVASTIGMINE", "4.6", "mg"),),
        "plegridy-125": (("PEGINTERFERON BETA-1A", "125", "µg"),),
        "plegridy-start": (("PEGINTERFERON BETA-1A", "63", "µg"),),
    }

    async def search(self, query: Any) -> SearchResult:
        return SearchResult(
            tuple(
                SearchMatch(Market.SA, n, score, False, (MatchReason("fuzzy", 1, score),))
                for n, score in self.ANSWERS[query.text].items()
            )
        )

    async def get_cards(
        self, market: Market, register_numbers: Sequence[str]
    ) -> tuple[ProductCard, ...]:
        return tuple(
            replace(
                card("1"),
                register_number=n,
                trade_name_en=self.PRODUCTS[n][0],
                dosage_form_en=self.PRODUCTS[n][1],
                ingredient_names=(self.PRODUCTS[n][2],),
                ingredients=tuple(IngredientDetail(*line) for line in self.DETAILS.get(n, ())),
            )
            for n in register_numbers
        )


@pytest.mark.parametrize(
    ("read", "expected"),
    [
        # a real shelf: the closest products were two of other companies, and Crestor was not there
        ("Crestor Rosuvastatin 10 mg", {"crestor": 0.95, "crevast": 0.53, "emiros": 0.53}),
        # the ingredient beside the name is not this product's: something was misread, so neither
        # is sure, and the name that was read comes first
        ("Brufen Paracetamol", {"brufen": 0.5, "adol": 0.55}),
        # the form tells which of two products of one name it is
        ("Penetro orodispersible tablet", {"melts": 1.0, "arpenia": 0.53, "swallowed": 0.5}),
        # a real box: its registered name is only longer by the form, and "aqueous" is no name
        ("Defonex Aqueous Nasal Spray", {"defonex": 0.95, "avocom": 0.53}),
        ("Defonex", {"defonex": 0.95}),
        # where the registered name has the word too, the nasal spray stays before the ointment
        ("Avocom Aqueous Nasal Spray", {"avocom": 0.95, "avocom-skin": 0.5}),
        # only the company: the name lacks the ingredient, which says which product it is
        ("Dawaa Health", {"glycerin": 0.59, "tretinoin": 0.57}),
        # the name was read in full, and the strength tells the tablet from the gel
        ("Olfen 50 mg", {"olfen-50": 0.95, "olfen-gel": 0.95}),
        # a pen, as its box says it
        ("Kesimpta solution for injection in pre-filled pen", {"kesimpta": 1.0}),
        # "B10" is no strength and nothing the registry states beside the name: another product
        ("Engerix-B", {"engerix": 1.0, "engerix-b10": 0.77}),
    ],
)
async def test_what_the_registry_states_of_a_product_does_not_count_against_its_name(
    read: str, expected: dict[str, float]
) -> None:
    registry = RealAnswers()

    found = await SearchCandidateFinder(registry, cast(Any, registry)).find(read, 5)

    assert {c.register_number: c.score for c in found} == expected
    assert found[0].register_number == next(iter(expected))
