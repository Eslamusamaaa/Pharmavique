"""Whether the stored picture of one registration may stand for another registration.

One medicine is often registered several times (a pack size, a renewed licence) and the picture was
stored under one of them. Only the same company's product with the same active ingredients counts.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from pharmavique.media.domain.placeholders import form_group
from pharmavique.media.domain.product import ProductRef


class Relation(StrEnum):
    SAME = "same"  # same company, name, ingredients, strengths and dosage form
    SAME_BRAND = "same_brand"  # the same, in another strength


@dataclass(frozen=True, slots=True)
class Registered:
    ref: ProductRef
    dosage_form: str | None


_NAME_WORD = re.compile(r"[a-z]{3,}")


def brand_key(product: Registered) -> tuple[str, str, frozenset[str]] | None:
    """What two registrations of one brand share; None when the name is no brand: a missing name,
    or a generic one ("LIDOCAINE 5%"), whose box looks different at every maker."""
    ref = product.ref
    words = _NAME_WORD.findall((ref.trade_name_en or "").lower())
    company = " ".join((ref.marketing_company or "").lower().split())
    ingredients = frozenset(" ".join(name.lower().split()) for name in ref.ingredient_names)
    if not words or not company or not ingredients:
        return None
    if any(words[0] in name for name in ingredients):
        return None
    return words[0], company, ingredients


def relation(product: Registered, other: Registered) -> Relation | None:
    key = brand_key(product)
    if key is None or key != brand_key(other):
        return None
    form, other_form = product.dosage_form, other.dosage_form
    if form_group(form) != form_group(other_form):
        return None
    same_form = (form or "").strip().lower() == (other_form or "").strip().lower()
    if same_form and form and sorted(product.ref.strengths) == sorted(other.ref.strengths) != []:
        return Relation.SAME
    return Relation.SAME_BRAND
