"""What a scan of a box or a prescription produces (AI_ARCHITECTURE.md section 4).

Rules: every line needs review by a person (nothing is auto-confirmed); a prescription's dose or
instructions are never read into a value: they are always "غير واضح" for the pharmacist to
confirm (owner's decision and CLAUDE.md: no dosing). The image itself is never part of a result.
A line whose name is not matched with confidence is marked `uncertain`: the app then asks the person
to confirm among the closest names or to retake the photo, instead of guessing.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from pharmavique.shared_kernel.text import normalize_text

UNCLEAR_DOSE = "غير واضح"
MAX_LINES = 15
MAX_SHELF_LINES = 40  # a shelf photo holds many boxes; every one still needs review
# A line is "confident" when the registry name that matches best scores at least this much (the
# name score runs from 0 to 1: a name printed exactly scores about 0.95 or more, one misspelled
# letter about 0.7, an unrelated word 0.5 at most; probed on 2026-11-25 with typed names, not
# photos). Not yet tuned on real photos: `scripts/scan_eval.py` prints the trade-off to choose it.
DEFAULT_MIN_SCORE = 0.9


class ScanKind(StrEnum):
    BOX = "box"
    PRESCRIPTION = "prescription"
    SHELF = "shelf"  # many boxes in one photo, for a pharmacist to confirm one by one


@dataclass(frozen=True, slots=True)
class ExtractedLine:
    """One medicine as the vision model read it: the raw line, the name, strength and form."""

    raw_text: str
    name: str
    strength: str | None
    form: str | None

    def query(self) -> str:
        """What is looked up in the registry: the name with its strength and form when read (the
        form is compared with each product's, not searched)."""
        return " ".join(part for part in (self.name, self.strength, self.form) if part).strip()


@dataclass(frozen=True, slots=True)
class IdentifiedMedicine:
    """What the identifying model says about one medicine in the extracted text: the line it came
    from (copied from the text) and the name as the registry spells it, with strength and form."""

    source_text: str
    name: str
    strength: str | None
    form: str | None


MAX_TEXT_LINES = 120  # lines of extracted text looked at (a crowded shelf, a long prescription)
_MIN_SHARED = 0.8  # share of a fragment's words that must be in the text


_DIGIT = r"[0-9\u0660-\u0669]"
# a list number before a written line: "1.", "2)", "3-" (also in Arabic-Indic digits)
_NUMBERING = re.compile(rf"^\s*[(\[]?{_DIGIT}{{1,2}}\s*[.)\]\-:]\s*")
# a strength as written: a number and a unit, maybe per a volume ("250mg/5ml", "0.05%", "500 ملغ")
_UNIT = r"(?:mg|mcg|µg|g|gm|ml|iu|%|ملغ|ملجم|مجم|مغ|جم|جرام|غم|غرام|مل|وحدة)"
_WRITTEN_STRENGTH = re.compile(
    rf"{_DIGIT}+(?:[.,\u066b]{_DIGIT}+)?\s*{_UNIT}(?:\s*/\s*{_DIGIT}*(?:[.,]{_DIGIT}+)?\s*{_UNIT})?"
    r"(?![A-Za-z\u0600-\u06ff])",
    re.IGNORECASE,
)


# where a dose starts on a line with no strength: a lone number with words after it ("2 puffs";
# "Omega 3" ends with its number), a frequency ("od", "prn") or an Arabic dose word ("حبة")
_DOSE_START = re.compile(
    rf"\s(?:{_DIGIT}+(?:[.,]{_DIGIT}+)?(?=\s)"
    r"|(?:od|bd|bid|tds|tid|qid|qds|prn|stat|nocte|mane|daily|sos)(?![A-Za-z])"
    r"|(?:حبة|حبه|حبتين|ملعقة|ملعقه|مرة|مره|مرتين|قبل|بعد|عند|كل)(?![؀-ۿ]))",
    re.IGNORECASE,
)


def name_part(line: str) -> str:
    """The part of a written line that names the medicine: without the list number before it, and
    up to the end of its first strength, since what follows is the form and the dose ("1 x 2 for
    7 days"). A line with no strength ends before its dose ("Ventolin inh 2 puffs prn" gives
    "Ventolin inh")."""
    text = _NUMBERING.sub("", line, count=1).strip()
    strength = _WRITTEN_STRENGTH.search(text)
    if strength and strength.start() > 0:
        return text[: strength.end()].strip()
    dose = _DOSE_START.search(text)
    return text[: dose.start()].strip() if dose else text


# an amount of active ingredient: a number and a mass unit (a volume such as "5 ml" is not one)
_AMOUNT = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(mg|mcg|µg|g|gm|iu|ملغ|ملجم|مجم|مغ|جم|جرام|غم|غرام)(?![A-Za-z؀-ۿ])",
    re.IGNORECASE,
)
_TO_MG = {"mcg": Decimal("0.001"), "µg": Decimal("0.001"), "g": Decimal(1000), "gm": Decimal(1000)}
_TO_MG.update(dict.fromkeys(("جم", "جرام", "غم", "غرام"), Decimal(1000)))
_DIGITS = str.maketrans({0x0660 + n: str(n) for n in range(10)} | {0x066B: "."})  # Arabic-Indic


def strengths_in(text: str) -> frozenset[Decimal]:
    """The amounts of active ingredient written in a text, in mg (or IU): "250mg/5ml" gives 250,
    "1 g" gives 1000. A volume is not a strength: two suspensions both "per 5 ml" differ."""
    found = set()
    for number, unit in _AMOUNT.findall(text.translate(_DIGITS)):
        value = Decimal(number.replace(",", "."))
        found.add((value * _TO_MG.get(unit.lower(), Decimal(1))).normalize())
    return frozenset(found)


def other_strength(name: str, written: str) -> bool:
    """`name` carries a strength, the written line another one and not that."""
    named, read = strengths_in(name), strengths_in(written)
    return bool(named and read and not named & read)


def text_lines(text: str) -> list[str]:
    """The non-empty lines of an extracted text, in order, at most `MAX_TEXT_LINES`."""
    return [line.strip() for line in text.splitlines() if line.strip()][:MAX_TEXT_LINES]


def appears_in(fragment: str, text: str) -> bool:
    """Whether `fragment` was really in `text`: as a whole, or at least 80% of its words (a model
    may drop a mark or join two lines). Comparison is on the normalized search form."""
    words = normalize_text(fragment).split()
    if not words:
        return False
    normalized = normalize_text(text)
    if " ".join(words) in normalized:
        return True
    present = set(normalized.split())
    return sum(word in present for word in words) / len(words) >= _MIN_SHARED


@dataclass(frozen=True, slots=True)
class MatchCandidate:
    register_number: str
    trade_name_ar: str | None
    trade_name_en: str | None
    score: float
    # found by its active ingredient, not by its name: one of the products with that ingredient,
    # never the product on the box (a PROSTIN E2 box read as "Dinoprostone" gave PROPESS)
    by_ingredient: bool = False
    # its name carries a strength, and not the one written ("Amoxil 250mg/5ml" gave the 125 mg/5 ml
    # suspension): another product of the brand
    strength_differs: bool = False
    # a form was read, and this product has another one (an injection for "Ventolin inh", a
    # capsule for "250mg/5ml")
    form_differs: bool = False


class LineConfidence(StrEnum):
    CONFIDENT = "confident"
    UNCERTAIN = "uncertain"


def assess(candidates: tuple[MatchCandidate, ...], min_score: float) -> LineConfidence:
    """Confident only when a candidate found by its name, with the strength and form written,
    reaches `min_score`."""
    named = [
        candidate.score
        for candidate in candidates
        if not (candidate.by_ingredient or candidate.strength_differs or candidate.form_differs)
    ]
    if not named:
        return LineConfidence.UNCERTAIN
    return LineConfidence.CONFIDENT if max(named) >= min_score else LineConfidence.UNCERTAIN


@dataclass(frozen=True, slots=True)
class LineResult:
    line: ExtractedLine
    candidates: tuple[MatchCandidate, ...]
    dose: str | None  # UNCLEAR_DOSE on prescriptions, None on boxes; never a read value
    needs_review: bool = True  # always true: a person confirms every line
    confidence: LineConfidence = LineConfidence.UNCERTAIN  # the safe default


@dataclass(frozen=True, slots=True)
class ScanResult:
    kind: ScanKind
    lines: tuple[LineResult, ...]

    @property
    def status(self) -> str:
        return "needs_review" if self.lines else "nothing_read"
