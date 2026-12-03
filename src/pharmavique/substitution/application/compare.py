"""Turn catalog facts into product specs and assess them with the equivalence rules.

Conservative on purpose: an ingredient is identified by its normalized name, a strength is only
read when its unit can be read without a guess, and two dosage forms count as one family only when
they read into the same parts (`domain.forms`). Everything else is "unknown", which can never yield
"equivalent".
"""

import re
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from pharmavique.shared_kernel.errors import InvariantViolation
from pharmavique.substitution.contracts.queries import Comparison, ProductFacts
from pharmavique.substitution.domain.equivalence import Finding, assess
from pharmavique.substitution.domain.forms import compare_forms, same_route
from pharmavique.substitution.domain.spec import DosageFormFamily, IngredientStrength, ProductSpec
from pharmavique.substitution.domain.strength import (
    AnyUnit,
    NamedUnit,
    Quantity,
    Strength,
    Unit,
)

# How the registry writes each unit ("µ" alone is left out: micro of what is not said).
_UNIT_SPELLINGS: dict[str, Unit] = {
    "mcg": Unit.MCG, "µg": Unit.MCG, "μg": Unit.MCG, "ug": Unit.MCG, "mg": Unit.MG,
    "g": Unit.G, "gm": Unit.G, "kg": Unit.KG, "µl": Unit.MCL, "μl": Unit.MCL, "ul": Unit.MCL,
    "ml": Unit.ML, "l": Unit.L, "iu": Unit.IU, "i.u": Unit.IU, "i.u.": Unit.IU,
    "million iu": Unit.MILLION_IU, "u": Unit.UNIT, "unit": Unit.UNIT, "units": Unit.UNIT,
    "mmol": Unit.MMOL, "meq": Unit.MEQ, "kbq": Unit.KBQ, "mbq": Unit.MBQ,
}  # fmt: skip
_NAMED = re.compile(r"[a-z][a-z0-9\-]*(?: [a-z][a-z0-9\-]*)*")
_PER = re.compile(r"(\d+(?:\.\d+)?)?\s*(.+)")
# "%", "% (W/V)", "(V/V) %": a percent and, when written, what it is of what.
_PERCENT = re.compile(r"(?:\(([wv])/([wv])\)\s*)?%\s*(?:\(([wv])/([wv])\))?")
_PERCENT_BASIS = {"w": Unit.G, "v": Unit.ML}


# Words in a trade name that say how the product is released or taken. The registry sometimes
# writes the same plain dosage form for both ("Tablet" for PANADOL SOLUBLE and for a plain tablet,
# "Tablet" for an enteric-coated RAZON): two names that differ here are never called equivalent.
_RELEASE_WORDS = {
    "soluble": "soluble", "effervescent": "effervescent", "eff": "effervescent",
    "dispersible": "dispersible", "orodispersible": "orodispersible", "odt": "orodispersible",
    "chewable": "chewable", "sublingual": "sublingual",
    "ec": "enteric", "enteric": "enteric", "gastro": "enteric", "delayed": "modified",
    "retard": "modified", "sr": "modified", "xr": "modified", "er": "modified", "xl": "modified",
    "mr": "modified", "cr": "modified", "la": "modified", "prolonged": "modified",
    "extended": "modified", "sustained": "modified", "controlled": "modified",
    "modified": "modified", "depot": "modified",
    # the device: a vial, a pre-filled pen or syringe, a cartridge, an inhaler
    "pen": "pen", "solostar": "pen", "flexpen": "pen", "kwikpen": "pen", "flextouch": "pen",
    "penfill": "cartridge", "cartridge": "cartridge", "syringe": "syringe", "pfs": "syringe",
    "prefilled": "syringe", "vial": "vial", "ampoule": "ampoule", "amp": "ampoule",
    "inhaler": "inhaler", "evohaler": "inhaler", "diskus": "inhaler", "turbuhaler": "inhaler",
    "accuhaler": "inhaler", "ellipta": "inhaler", "respimat": "inhaler", "nebuliser": "nebuliser",
    "nebulizer": "nebuliser",
}  # fmt: skip
# Biologics: two brands of one biologic are biosimilars, and whether one may replace another is a
# decision for the pharmacist or doctor, never a computed "equivalent".
_BIOLOGIC = re.compile(
    r"mab\b|cept\b|insulin|filgrastim|epoetin|somatropin|interferon|octocog|nonacog|follitropin"
    r"|teriparatide|\balfa\b|\bbeta\b|factor",
    re.IGNORECASE,
)
# Strengths printed in a trade name: "500 mg", "1 G", "16/12.5MG", "0.016 G/12.5 MG", and an
# amount in a volume, "250 MG/20 ML", "12.5 MG/ML".
_AMOUNT_UNIT = r"mg|mcg|µg|ug|gm|g|iu|i\.u"
_NAME_STRENGTH = re.compile(
    rf"(?P<conc>\d+(?:\.\d+)?)\s*(?P<conc_unit>{_AMOUNT_UNIT})\s*/\s*(?P<volume>\d+(?:\.\d+)?)?"
    r"\s*(?P<volume_unit>ml|l)\b"
    rf"|(?P<first>\d+(?:\.\d+)?)\s*(?:(?P<first_unit>{_AMOUNT_UNIT})\b)?\s*/\s*"
    rf"(?P<second>\d+(?:\.\d+)?)\s*(?P<second_unit>{_AMOUNT_UNIT})\b"
    rf"|(?P<alone>\d+(?:\.\d+)?)\s*(?P<alone_unit>{_AMOUNT_UNIT})\b",
    re.IGNORECASE,
)


def _amount(
    number: str, unit: str, volume: str | None = None, volume_unit: str | None = None
) -> Fraction | None:
    """One printed amount in the domain's base units: mg (or IU), per ml when in a volume."""
    strength = parse_strength(number, unit.lower().replace(".", ""))
    if strength is None:
        return None
    value = strength.normalized().value
    if volume_unit:
        per = parse_strength(volume or "1", volume_unit)
        if per is None:
            return None
        value /= per.normalized().value
    return value


def _printed_strengths(trade_name: str | None) -> frozenset[Fraction]:
    found: set[Fraction | None] = set()
    for match in _NAME_STRENGTH.finditer(trade_name or ""):
        if match["conc"]:
            found.add(
                _amount(match["conc"], match["conc_unit"], match["volume"], match["volume_unit"])
            )
        elif match["alone"]:
            found.add(_amount(match["alone"], match["alone_unit"]))
        else:
            found.add(_amount(match["first"], match["first_unit"] or match["second_unit"]))
            found.add(_amount(match["second"], match["second_unit"]))
    return frozenset(value for value in found if value is not None)


def _registry_strengths(facts: ProductFacts) -> frozenset[Fraction]:
    """Each registered strength in base units (mg, or mg per ml), and the total of the amounts:
    names often print the total of a combination ("AUGMENTIN 1 G" is 875 mg + 125 mg)."""
    amounts: set[Fraction] = set()
    found: set[Fraction] = set()
    for line in facts.ingredients:
        strength = parse_strength(line.strength, line.unit)
        if strength is None:
            continue
        normalized = strength.normalized()
        found.add(normalized.value)
        if normalized.per is None:
            amounts.add(normalized.value)
    if len(amounts) > 1:
        found.add(sum(amounts, Fraction(0)))
    return frozenset(found)


def _name_agrees(facts: ProductFacts) -> bool:
    """Every strength printed in the name is one of the registry's strengths. The registry itself
    is sometimes wrong (GARDIA PLUS 8/12.5 is recorded with 16 mg): such a product is never called
    equivalent on the registry's numbers alone."""
    printed = _printed_strengths(facts.trade_name)
    return not printed or printed <= _registry_strengths(facts)


def _biologic(facts: ProductFacts) -> bool:
    return any(_BIOLOGIC.search(line.name) for line in facts.ingredients)


_WORD = re.compile(r"[a-z]+")


def _release(trade_name: str | None) -> frozenset[str] | None:
    """The release and form words of a name ("E.C" reads as "ec"); None when there is no name."""
    if not trade_name:
        return None
    words = _WORD.findall(trade_name.lower().replace(".", ""))
    return frozenset(_RELEASE_WORDS[w] for w in words if w in _RELEASE_WORDS)


def _same_presentation(base: ProductFacts, other: ProductFacts) -> bool:
    """The same route, the same release and device words in the names, no biologic, and names
    whose printed strengths agree with the registry: an IV and an IM vial of one drug, a soluble and
    a plain tablet, a vial and a pen, or two biosimilars are for a pharmacist to judge."""
    if not same_route(base.route, other.route):
        return False
    if _biologic(base) or _biologic(other):
        return False
    if not (_name_agrees(base) and _name_agrees(other)):
        return False
    mine, theirs = _release(base.trade_name), _release(other.trade_name)
    return mine is None or theirs is None or mine == theirs


def _normalized(text: str) -> str:
    return " ".join(text.upper().split())


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text.strip())
    except (InvalidOperation, AttributeError):
        return None
    return value if value.is_finite() and value > 0 else None


def _unit(text: str) -> AnyUnit | None:
    """A unit as the registry writes it, or None. A name of letters with no known factor ("LfU",
    "ELISA unit") is a named unit; anything with digits or marks that is not listed is unread."""
    spelled = " ".join(text.lower().split())
    if spelled in _UNIT_SPELLINGS:
        return _UNIT_SPELLINGS[spelled]
    return NamedUnit(spelled) if _NAMED.fullmatch(spelled) else None


def parse_strength(amount: str | None, unit: str | None) -> Strength | None:
    """A strength the domain can compare, or None when it cannot be read without guessing."""
    if amount is None or unit is None:
        return None
    value = _decimal(amount)
    written = " ".join(unit.lower().split())
    if value is None or not written:
        return None
    percent = _PERCENT.fullmatch(written)
    if percent is not None:
        basis = [part for part in percent.groups() if part]
        if not basis:
            return Strength(Quantity(value, Unit.PERCENT))
        of, per = _PERCENT_BASIS[basis[0]], _PERCENT_BASIS[basis[1]]
        return Strength(Quantity(value, of), Quantity(Decimal(100), per))
    pieces = written.split("/")
    if len(pieces) > 2:
        return None
    numerator = _unit(pieces[0])
    if numerator is None:
        return None
    if len(pieces) == 1:
        return Strength(Quantity(value, numerator))
    match = _PER.fullmatch(pieces[1].strip())
    per_unit = _unit(match.group(2)) if match is not None else None
    if match is None or per_unit is None:
        return None
    per_amount = _decimal(match.group(1)) if match.group(1) else Decimal(1)
    if per_amount is None:
        return None
    return Strength(Quantity(value, numerator), Quantity(per_amount, per_unit))


def _spec(facts: ProductFacts, family: DosageFormFamily | None) -> ProductSpec | None:
    names = [_normalized(i.name) for i in facts.ingredients]
    if not names or len(names) != len(set(names)):
        return None  # empty or repeated lines: not something the rules can compare
    try:
        return ProductSpec(
            product_id=facts.product_id,
            ingredients=tuple(
                IngredientStrength(name, parse_strength(i.strength, i.unit))
                for name, i in zip(names, facts.ingredients, strict=True)
            ),
            form_family=family,
        )
    except InvariantViolation:
        return None


_ONE = DosageFormFamily("same")


def _families(
    base: ProductFacts, other: ProductFacts
) -> tuple[DosageFormFamily | None, DosageFormFamily | None]:
    """The form families the rules compare: one family when the forms read the same and the
    presentation agrees, two when the forms differ, unknown otherwise (a pharmacist decides)."""
    finding = compare_forms(base.dosage_form, other.dosage_form)
    if finding is Finding.DIFFERENT:
        return _ONE, DosageFormFamily("other")
    if finding is Finding.SAME and _same_presentation(base, other):
        return _ONE, _ONE
    return _ONE, None


class CompareProductsHandler:
    """Implements `EquivalenceQueries` with the domain's `assess`."""

    def compare(self, base: ProductFacts, others: Sequence[ProductFacts]) -> tuple[Comparison, ...]:
        results: list[Comparison] = []
        for other in others:
            base_family, family = _families(base, other)
            base_spec = _spec(base, base_family)
            other_spec = _spec(other, family)
            if base_spec is None or other_spec is None:
                results.append(
                    Comparison(
                        other.product_id,
                        "possible_needs_pharmacist_check",
                        "unknown",
                        "unknown",
                        "unknown",
                    )
                )
                continue
            outcome = assess(base_spec, other_spec)
            results.append(
                Comparison(
                    other.product_id,
                    outcome.verdict.value,
                    outcome.ingredients.value,
                    outcome.strength.value,
                    outcome.form_family.value,
                )
            )
        return tuple(results)
