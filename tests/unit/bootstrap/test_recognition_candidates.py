"""Scan candidates: among products of one brand the strength and form read decide the order."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any, ClassVar, cast

from pharmavique.bootstrap.recognition_candidates import SearchCandidateFinder
from pharmavique.catalog.contracts.queries import ProductCard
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
