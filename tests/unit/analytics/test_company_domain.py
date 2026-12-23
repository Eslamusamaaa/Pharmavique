"""One company's side of the registry: its name, its products and who else sells the same."""

from dataclasses import replace
from decimal import Decimal

from pharmavique.analytics.domain.company import (
    CompanyCount,
    build_overview,
    compare_with_rivals,
    find_companies,
    merge_spellings,
)
from pharmavique.analytics.domain.market import IngredientLine, MarketProduct


def product(
    number: str,
    company: str = "Mine",
    names: tuple[tuple[str, str | None], ...] = (("Paracetamol", "500"),),
    form: str | None = "TABLET",
    price: str | None = "10",
    status: str = "listed",
) -> MarketProduct:
    return MarketProduct(
        market="SA",
        register_number=number,
        trade_name_en=f"Drug {number}",
        trade_name_ar=None,
        ingredients=tuple(IngredientLine(n, s, "MG" if s else None) for n, s in names),
        dosage_form=form,
        marketing_company=company,
        listing_status=status,
        price_amount=Decimal(price) if price is not None else None,
        price_currency_code="SAR" if price is not None else None,
        price_currency_basis="owner_assumption" if price is not None else None,
    )


def test_one_company_written_in_two_ways_is_one_company() -> None:
    # the registry has "AbbVie Inc" and "ABBVIE Inc.": counted apart, a company rivals itself
    merged = merge_spellings(
        [
            CompanyCount("AbbVie Inc", 3, 0),
            CompanyCount("ABBVIE Inc.", 9, 1),
            CompanyCount("Abbvie Limited", 2, 0),
        ]
    )

    assert [(c.name, c.listed, c.withdrawn) for c in merged] == [
        ("ABBVIE Inc.", 12, 1),
        ("Abbvie Limited", 2, 0),
    ]
    assert merged[0].spellings == ("ABBVIE Inc.", "AbbVie Inc")


def test_companies_are_found_by_any_part_of_the_name_and_the_start_comes_first() -> None:
    companies = merge_spellings(
        [
            CompanyCount("Saudi Tabuk Trading", 50, 0),
            CompanyCount("Tabuk Pharmaceutical", 20, 0),
            CompanyCount("Jazeera", 90, 0),
        ]
    )

    assert [c.name for c in find_companies(companies, "tabuk", 10)] == [
        "Tabuk Pharmaceutical",
        "Saudi Tabuk Trading",
    ]
    assert [c.name for c in find_companies(companies, None, 2)] == [
        "Jazeera",
        "Saudi Tabuk Trading",
    ]
    assert find_companies(companies, "zzz", 10) == ()


def test_the_overview_counts_and_lists_a_companys_own_products() -> None:
    rows = [
        product("2", price="30"),
        product("1", price="10"),
        product("3", names=(("Ibuprofen", "200"),), form="SYRUP", price=None),
        product("4", status="withdrawn"),
    ]

    overview = build_overview("Mine", rows)

    assert (overview.listed, overview.withdrawn, overview.ingredient_sets) == (3, 1, 2)
    assert overview.without_price == 1
    assert (overview.price_ranges[0].lowest, overview.price_ranges[0].highest) == (10, 30)
    assert overview.forms == (("TABLET", 2), ("SYRUP", 1))
    assert [p.register_number for p in overview.products] == ["1", "2", "3", "4"]


def test_rivals_sell_the_same_ingredients_strength_and_form() -> None:
    mine = [product("1", price="12")]
    others = [
        product("2", "Beta", price="9"),
        product("3", "Gamma", price="15"),
        product("4", "Beta", names=(("Paracetamol", "1000"),)),  # another strength
        product("5", "Beta", form="SYRUP"),  # another form
        product("6", "Beta", names=(("Paracetamol", "500"), ("Caffeine", "65"))),  # another set
        product("7", "Delta", status="withdrawn"),  # off the registry
    ]

    view = compare_with_rivals(mine, others)

    (cell,) = view.cells
    assert [p.register_number for p in cell.mine] == ["1"]
    assert [p.register_number for p in cell.rivals] == ["2", "3"]  # the lowest price first
    assert cell.companies == 2
    assert (cell.rival_prices[0].lowest, cell.rival_prices[0].highest) == (9, 15)
    assert view.top_rivals == (("Beta", 1), ("Gamma", 1))
    assert view.alone == 0


def test_a_product_nobody_else_sells_is_counted_as_alone() -> None:
    view = compare_with_rivals([product("1"), product("2", form="SYRUP")], [product("3", "Beta")])

    assert [len(c.rivals) for c in view.cells] == [1, 0]  # the most contested first
    assert view.alone == 1


def test_a_product_with_no_stated_strength_or_form_is_not_compared() -> None:
    # "not stated" is not a strength: two products that say nothing are not known to be the same
    mine = [product("1", names=(("Paracetamol", None),)), product("2", form=None)]
    others = [product("3", "Beta", names=(("Paracetamol", None),)), product("4", "Beta", form=None)]

    view = compare_with_rivals(mine, others)

    assert view.cells == ()
    assert view.not_compared == 2


def test_a_rival_without_a_price_comes_after_the_priced_ones() -> None:
    view = compare_with_rivals(
        [product("1")], [product("2", "Beta", price=None), product("3", "Gamma", price="99")]
    )

    assert [p.register_number for p in view.cells[0].rivals] == ["3", "2"]


def test_a_rival_written_in_two_ways_counts_once() -> None:
    view = compare_with_rivals(
        [product("1")], [product("2", "AbbVie Inc"), product("3", "ABBVIE Inc.")]
    )

    assert view.cells[0].companies == 1
    assert len(view.top_rivals) == 1


def rival_numbers(mine: tuple[str, str], other: tuple[str, str]) -> list[str]:
    def one(number: str, company: str, strength: tuple[str, str]) -> MarketProduct:
        line = IngredientLine("Meropenem", *strength)
        return replace(product(number, company), ingredients=(line,))

    view = compare_with_rivals([one("1", "Mine", mine)], [one("2", "Beta", other)])
    return [p.register_number for p in view.cells[0].rivals]


def test_the_same_strength_in_another_unit_is_the_same_strength() -> None:
    # the registry writes meropenem as "1000 mg" for some companies and "1 g" for others
    assert rival_numbers(("1000", "mg"), ("1", "g")) == ["2"]
    assert rival_numbers(("0.5", "mg"), ("500", "µg")) == ["2"]
    assert rival_numbers(("10", "mg/ml"), ("10", "g/l")) == ["2"]
    assert rival_numbers(("0.30", "%"), ("0.3", "%")) == ["2"]


def test_strengths_of_different_kinds_are_never_made_equal() -> None:
    assert rival_numbers(("500", "mg"), ("500", "mg/ml")) == []
    assert rival_numbers(("1", "%"), ("10", "mg/ml")) == []  # a percent does not say of what
    assert rival_numbers(("100", "IU"), ("100", "mg")) == []
    assert rival_numbers(("16/12.5", "mg"), ("16", "mg")) == []
