"""When the picture of one registration may stand for another one."""

import pytest

from pharmavique.media.domain.product import ProductRef
from pharmavique.media.domain.same_medicine import Registered, Relation, relation
from pharmavique.shared_kernel.market import Market


def drug(
    name: str | None = "BETATEN 100MG F.C. TABS",
    strength: str = "100 mg",
    form: str | None = "Film-coated tablet",
    company: str | None = "SPIMACO",
    ingredient: str = "ATENOLOL",
) -> Registered:
    ref = ProductRef(Market.SA, "1", name, None, (ingredient,), company, (strength,))
    return Registered(ref, form)


def test_a_second_registration_of_the_same_product_is_the_same() -> None:
    assert relation(drug(), drug("Betaten", company="Spimaco ")) is Relation.SAME


def test_another_strength_is_the_same_brand_only() -> None:
    assert relation(drug(), drug("BETATEN 50MG", "50 mg")) is Relation.SAME_BRAND


@pytest.mark.parametrize(
    "other",
    [
        drug("NORMOTEN 100 MG"),  # another brand
        drug(company="Jamjoom"),  # another maker
        drug(company=None),
        drug(name=None),
        drug(ingredient="ATENOLOL, CHLORTALIDONE"),  # another medicine with the brand's name
        drug(form="Solution for injection"),  # a box of ampoules is no picture of tablets
    ],
)
def test_anything_else_is_not_related(other: Registered) -> None:
    assert relation(drug(), other) is None


def test_a_generic_name_is_no_brand() -> None:
    # "FENTANYL ampoule" once took the picture of a fentanyl patch
    fentanyl = drug("FENTANYL 50 mcg", ingredient="FENTANYL CITRATE")

    assert relation(fentanyl, fentanyl) is None
