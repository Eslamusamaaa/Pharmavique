"""Numbers, units and register numbers as written in answers, registry rows and documents.

One reading for every check (evaluation report 2026-12-03, root cause A). Five places used to read
numbers each in their own way, and none read a thousands separator: "25,697.15 ريال" was checked as
"697.15", so every price of 1,000 riyal or more could vanish from an answer, and "رقم التسجيل
42-222-10" was taken for an invented phone number.

A number keeps every reading its writing allows, never one guessed: "2 500 mg" may be 2500 mg or
"2" then "500 mg", "1,250" may be 1250 or a decimal comma. A check asks whether any reading is
known. Digits may be ASCII, Arabic-Indic or Persian, with the Arabic decimal mark (U+066B) and
thousands mark (U+066C).
"""

import re
from dataclasses import dataclass
from decimal import Decimal

# Arabic-Indic and Persian digits, the Arabic decimal and thousands marks, the Arabic percent sign:
# one character for one character, so positions in the translated text are positions in the text.
_DIGITS = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬٪",  # noqa: RUF001
    "01234567890123456789.,%",
)


def ascii_digits(text: str) -> str:
    """`text` with every digit and number mark in ASCII, of the same length."""
    return text.translate(_DIGITS)


# Each unit and how it is written, in English and Arabic (Saudi and Egyptian spellings).
_UNITS: dict[str, tuple[str, ...]] = {
    "mg": (
        "mg", "milligram", "milligrams", "ملجم", "مجم", "ملغ", "مغ", "ملغم", "ملليجرام",
        "مليجرام", "ملليغرام", "مليغرام",
    ),
    "mcg": (
        "mcg", "µg", "μg", "ug", "microgram", "micrograms", "microgm", "ميكروجرام", "ميكروغرام",
        "مكجم", "ميكروجم",
    ),
    "g": ("g", "gm", "gram", "grams", "جم", "جرام", "غرام", "غم", "جرامات"),
    "kg": ("kg", "كجم", "كيلوجرام", "كيلوغرام"),
    "ml": (
        "ml", "milliliter", "milliliters", "millilitre", "millilitres", "مل", "ملل", "مليلتر",
        "ملليلتر",
    ),
    "l": ("litre", "litres", "liter", "liters", "لتر"),
    "iu": (
        "iu", "i.u.", "i.u", "international unit", "international units", "وحدة دولية",
        "وحده دوليه", "وحدات دولية", "وحدات دوليه",
    ),
    "unit": ("unit", "units", "وحدة", "وحده", "وحدات"),
    "mmol": ("mmol", "ملي مول", "مليمول"),
    "meq": ("meq", "ملي مكافئ"),
    "kbq": ("kbq",),
    "mbq": ("mbq",),
    "%": ("%", "percent", "بالمئة", "بالمائة"),
    "sar": ("sar", "sr", "ر.س", "ريال", "ريالات"),
}  # fmt: skip
_CURRENCIES = frozenset({"sar"})
_SPELLINGS = {spelling: unit for unit, spellings in _UNITS.items() for spelling in spellings}

# The words of every medicine unit (not currencies), lower case: what a trade name's unit words
# are made of ("مياكالسيك 100 وحدة دولية").
UNIT_WORDS = frozenset(
    word
    for unit, spellings in _UNITS.items()
    if unit not in _CURRENCIES
    for spelling in spellings
    for word in spelling.split()
)
# The spellings as one regex alternation, longest first ("ملجم" before "مل", "gm" before "g").
UNIT_PATTERN = "|".join(re.escape(s) for s in sorted(_SPELLINGS, key=len, reverse=True))


def unit_of(spelling: str) -> str | None:
    """The unit a spelling stands for ("Mg" is "mg"), or None."""
    return _SPELLINGS.get(" ".join(spelling.lower().split()))


_SEPARATOR = "[, \u00a0\u202f\u2009]"  # comma, space, no-break space, narrow and thin spaces
_NUMBER = re.compile(
    r"(?<![\d.,])"
    rf"(?:\d{{1,3}}(?:{_SEPARATOR}\d{{3}}(?!\d))+(?:\.\d+)?"  # 25,697.15 / 25 697.15
    r"|\d+,\d{1,2}(?!\d)"  # 1,5 (a decimal comma)
    r"|\d+(?:\.\d+)?)"
)
_UNIT_AFTER = re.compile(rf"\s*({UNIT_PATTERN})(?![A-Za-zء-ي])", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class NumberMention:
    text: str  # as written
    start: int
    end: int  # after the unit, when there is one
    values: frozenset[Decimal]  # every reading
    unit: str | None  # the unit right after it ("mg", "sar", "%"), or None
    unit_text: str | None  # the unit as written


def _readings(token: str) -> frozenset[Decimal]:
    """Every value `token` can stand for. A comma, or a decimal part after the groups, makes the
    groups certain ("25,697.15", "25 697.15"); groups split by spaces alone may be two numbers
    ("2 500 mg"), and one comma before three digits may be a decimal comma ("1,250")."""
    if re.fullmatch(r"\d+,\d{1,2}", token):
        return frozenset({Decimal(token.replace(",", "."))})  # a decimal comma
    whole, _, fraction = token.partition(".")
    groups = re.split(_SEPARATOR, whole)
    if len(groups) == 1:
        return frozenset({Decimal(token)})
    tail = f".{fraction}" if fraction else ""
    readings = {Decimal("".join(groups) + tail)}
    if "," not in whole and not fraction:
        readings.update(Decimal(group) for group in groups)  # the parts, read apart
    if len(groups) == 2 and "," in whole and not fraction:
        readings.add(Decimal(f"{groups[0]}.{groups[1]}"))
    return frozenset(readings)


def numbers_in(text: str) -> list[NumberMention]:
    """Every number of `text`, each with all its readings and the unit right after it."""
    plain = ascii_digits(text)
    found: list[NumberMention] = []
    for match in _NUMBER.finditer(plain):
        unit = _UNIT_AFTER.match(plain, match.end())
        found.append(
            NumberMention(
                text=text[match.start() : match.end()],
                start=match.start(),
                end=unit.end() if unit else match.end(),
                values=_readings(match.group(0)),
                unit=unit_of(unit.group(1)) if unit else None,
                unit_text=text[unit.start(1) : unit.end(1)] if unit else None,
            )
        )
    return found


# A thousands mark in a strength: a comma ("50,000 IU", but "0,025 mg" and "3,375 g" have a decimal
# comma), a space before "000" ("2 500 mg" may be two tablets), a dot before "000" of units, as SFDA
# writes "10.000 TU/ml" ("10.000 mg" may be ten).
_THOUSANDS = re.compile(
    r"(?<![\d.,])(?![0\u0660])(\d{1,3})"
    r"((?:[,\u066c]\d{3})+|(?:[ \u00a0\u202f\u2009][0\u0660]{3})+"
    r"|(?:\.000)+(?=\s*(?:i\.?\s?u|t?u|units?)\b))"
    r"(?!\d|\s*(?:g|gm|grams?)\b)",
    re.IGNORECASE,
)
_IU = re.compile(r"(?<![A-Za-z])I\.\s?U(?!\.?[A-Za-z])\.?", re.IGNORECASE)


def plain_amounts(text: str) -> str:
    """`text` with one spelling for an amount: "50,000 I.U." and "50 000 IU" are "50000 IU"."""
    joined = _THOUSANDS.sub(lambda found: found[1] + re.sub(r"\D", "", found[2]), text)
    return _IU.sub("IU", joined)


def known_values(texts: list[str] | tuple[str, ...]) -> set[Decimal]:
    """Every reading of every number in `texts`."""
    return {value for text in texts for mention in numbers_in(text) for value in mention.values}


# A register number: ten digits (new SFDA numbers) or the old form "42-222-10".
REGISTER_NUMBER = re.compile(r"(?<![\d-])(\d{10}|\d{1,3}-\d{1,3}-\d{2})(?![\d-])")


def register_numbers_in(text: str) -> list[str]:
    """The register numbers written in `text`, digits in ASCII."""
    return REGISTER_NUMBER.findall(ascii_digits(text))
