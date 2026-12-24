"""What a scan of a box or a prescription produces (AI_ARCHITECTURE.md section 4).

Rules: every line needs review by a person (nothing is auto-confirmed); a prescription's dose or
instructions are never read into a value: they are always "غير واضح" for the pharmacist to
confirm (owner's decision and CLAUDE.md: no dosing). The image itself is never part of a result.
A line whose name is not matched with confidence is marked `uncertain`: the app then asks the person
to confirm among the closest names or to retake the photo, instead of guessing.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from pharmavique.shared_kernel.names import brand_words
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
    """One medicine as the vision model read it: the raw line, the name, strength and form.
    `read_once`: two readers looked at the photo and only one of them wrote this name and strength
    (or the other failed), so it is never sure."""

    raw_text: str
    name: str
    strength: str | None
    form: str | None
    read_once: bool = False

    def query(self) -> str:
        """What is looked up in the registry: the name with its strength and form when read (the
        form is compared with each product's, not searched)."""
        return " ".join(part for part in (self.name, self.strength, self.form) if part).strip()


@dataclass(frozen=True, slots=True)
class IdentifiedMedicine:
    """What the identifying model says about one medicine in the extracted text: the line it came
    from (copied from the text) and the name, strength and form it picked out of that line."""

    source_text: str
    name: str
    strength: str | None
    form: str | None


MAX_TEXT_LINES = 120  # lines of extracted text looked at (a crowded shelf, a long prescription)
MAX_LINE_LENGTH = 200  # of one line; the longest of 1,235 real ones has 67 characters
_MIN_SHARED = 0.8  # share of a fragment's words that must be in the text


_DIGIT = r"[0-9\u0660-\u0669]"
_NUMBER = rf"{_DIGIT}+(?:[.,\u066b]{_DIGIT}+)?"
# a list number before a written line: "1.", "2)", "3-" (also in Arabic-Indic digits), and not the
# start of an amount ("0.9% Sodium Chloride")
_NUMBERING = re.compile(rf"^\s*[(\[]?{_DIGIT}{{1,2}}\s*[.)\]\-:](?!{_DIGIT})\s*")
# An amount by weight is a strength. One in units may be a strength ("Miacalcic 100 IU") or a dose
# ("Lantus 20 IU"), and a volume alone ("5 ml") is a dose or a pack.
_WEIGHT = r"(?:mg|mcg|\u00b5g|\u03bcg|g|gm|%|ملغ|ملجم|مجم|مغ|جم|جرام|غم|غرام)"
_UNIT = rf"(?:{_WEIGHT}|iu|وحدة)"
# a strength as written: its amounts with their unit, maybe per a volume ("250mg/5ml", "0.05%",
# "500 ملغ", "50mg + 12.5mg", "160/12.5 mg"). The space after a number has one place in the pattern:
# with two, every number of a long row ("1 / 1 / 1 ...") doubled the time a search took.
_WRITTEN_STRENGTH = re.compile(
    rf"(?<!{_DIGIT})(?:{_NUMBER}\s*(?:{_UNIT}\s*)?[/+\-]\s*)*{_NUMBER}\s*{_UNIT}"
    rf"(?:\s*[/\-]\s*(?:{_NUMBER})?\s*(?:ml|مل))?"
    r"(?![A-Za-z\u0600-\u06ff])",
    re.IGNORECASE,
)
_WEIGHED = re.compile(rf"{_DIGIT}\s*{_WEIGHT}(?![A-Za-z\u0600-\u06ff])", re.IGNORECASE)
_BARE_AMOUNT = re.compile(rf"\s*({_NUMBER}(?:\s*/\s*{_NUMBER})*)(?=\s|$)")  # "50", "50/250"


# where a dose starts: a number that does not end the line ("2 puffs", "1x3", "1BD"; "Omega 3" ends
# with its own), "x 5 days", a frequency or a way of taking it ("od", "sc"), an Arabic dose word
_DOSE_START = re.compile(
    rf"\s(?:(?!{_NUMBER}(?:\s*/\s*{_NUMBER})*$){_DIGIT}|[½¼¾]|[x\u00d7*]\s*{_DIGIT}"
    r"|(?:od|bd|bid|tds|tid|qid|qds|prn|stat|nocte|mane|daily|weekly|once|twice|sos|hs|qhs|po|sc"
    r"|im|iv)(?![A-Za-z])"
    r"|(?:حبة|حبه|حبتين|ملعقة|ملعقه|مرة|مره|مرتين|قبل|بعد|عند|كل)(?![؀-ۿ]))",
    re.IGNORECASE,
)


def name_part(line: str, kind: ScanKind) -> str:
    """The part of a written line that names the medicine: without the list number before it, and
    up to the end of its first strength, since what follows is the form and the pack. On a
    prescription the dose follows too, so a line with no strength ends before it ("Ventolin inh 2
    puffs prn" gives "Ventolin inh"); a strength may have lost its unit ("Nexium 40 1x1")."""
    text = name = _NUMBERING.sub("", line[:MAX_LINE_LENGTH], count=1).strip()
    strength = _WRITTEN_STRENGTH.search(text)
    if strength and strength.start() > 0:
        text, name = text[: strength.end()], text[: strength.start()].rstrip()
    dose = _DOSE_START.search(name) if kind is ScanKind.PRESCRIPTION else None
    if dose is None:
        return text
    bare = _BARE_AMOUNT.match(name, dose.start())
    if bare is None or not is_strength(bare.group(1), name):
        return name[: dose.start()].strip()
    return name[: bare.end()] if text == name else text


def split_strength(name: str) -> tuple[str, str | None]:
    """A name and the strength written after it: "Augmentin 1 g" gives "Augmentin" and "1 g"."""
    strength = _WRITTEN_STRENGTH.search(name)
    if strength is None or strength.start() == 0:
        return name, None
    return name[: strength.start()].strip(), strength.group()


# what makes the number before or after it a dose or a duration, whatever its size
_BEFORE_DOSE = frozenset({"x", "q", "for", "every", "كل", "لمده"})
_AFTER_DOSE = re.compile(
    r"ml|cc|puffs?|drops?|units?|u|spoons?|tsp|tbsp|d|days?|h|hrs?|hours?|weeks?|months?|times?"
    r"|مل|نقطه?|ملعقه|ملاعق|بخه|بخات|وحده|وحدات|يوم|ايام|ساعه|ساعات|مره|مرات|اسبوع|اسابيع|شهر|شهور"
)
_COUNTS = frozenset(map(Decimal, ("0.5", "1", "1.5", "2", "3", "4")))  # tablets taken at once


def states_unit(amount: str) -> bool:
    """An amount with its unit ("625 mg", "5%", "250mg/5ml"), wherever it is written."""
    return _WRITTEN_STRENGTH.fullmatch(amount.strip()) is not None


def is_strength(amount: str, line: str) -> bool:
    """Whether an amount is written on a line as a strength, not as a dose. Doctors leave the unit
    out, so "Euthyrox 50 1x1" is 50 and "Lasix 40 OD" is 40, but the 1 of "Nodosis 1BD" and the 2 of
    "Ventolin 2 puffs" say how much to take: a prescription's dose is never read into a value."""
    words, part = normalize_text(line).split(), normalize_text(amount).split()
    places = [i for i in range(len(words)) if part and words[i : i + len(part)] == part]
    if states_unit(amount):
        return bool(places)
    if not _BARE_AMOUNT.fullmatch(amount.strip()):
        return False  # "1BD", "1-0-1", "2 puffs"
    for place in places:
        before = words[place - 1] if place else ""
        after = next(iter(words[place + len(part) :]), "")
        if before in _BEFORE_DOSE or _AFTER_DOSE.fullmatch(after):
            continue
        if Decimal(part[-1]) not in _COUNTS or not after or after[0].isdigit():
            return True
    return False


# the sign after a trade name, or its letters where a reader wrote them apart ("TM بينترو")
_TRADEMARK = re.compile(r" ?(?:[\u2122\u2120\u00ae\u00a9]|\(TM\)|(?<![A-Za-z])TM(?![A-Za-z])) ?")


def without_trademarks(text: str) -> str:
    """A read text without trademark signs: they are printed beside a name and no part of it. No
    registered name has the word TM (9,291 names, 2026-12-24)."""
    return _TRADEMARK.sub(" ", text)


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


def brand_letters(name: str) -> str:
    """The letters of the brand in a name, whatever its spaces, marks and strength ("Pan-D 40mg"
    gives "pand"); empty when the text names none ("312.5mg/5ml")."""
    return "".join(word for word in brand_words(name) if not word[0].isdigit())


def stated_words(*texts: str | None) -> frozenset[str]:
    """The words the registry states of a product beside its name: its ingredients and its form. A
    letter alone is left out ("Hepatitis B"): it may be part of a name. "In" is the one short word
    of a form ("Solution for injection in pre-filled pen")."""
    words = normalize_text(" ".join(text for text in texts if text)).split()
    return frozenset(w for w in words if w.isalpha() and (len(w) > 2 or w == "in"))


def without_stated(name: str, stated: frozenset[str]) -> str:
    """A name without those words: a box prints them beside the name, and they are no part of it."""
    return " ".join(
        word
        for word in name.split()
        if not (read := set(normalize_text(word).split())) or not read <= stated
    )


def _numbers(text: str) -> frozenset[str]:
    return frozenset(word for word in normalize_text(text).split() if word[0].isdigit())


def _holds(words: list[str], name: str) -> bool:
    """Some words in a row make `name`, wherever its spaces are ("LES COL" is "LESCOL")."""
    for start in range(len(words)):
        run = ""
        for word in words[start:]:
            run += word
            if run == name:
                return True
            if not name.startswith(run):
                break
    return False


def written_in(text: str, name: str, strength: str | None) -> bool:
    """One line of `text` holds this name and every number of its strength: what a second reader
    must have written too before a name can be sure. The numbers are looked for on the line of the
    name, because another medicine's line may hold the same one."""
    brand = brand_letters(name)
    numbers = _numbers(f"{name} {strength or ''}")
    return bool(brand) and any(
        numbers <= _numbers(line) and _holds(normalize_text(line).split(), brand)
        for line in text_lines(text)
    )


def one_list(readings: Sequence[str]) -> str:
    """What several readers wrote about one shelf, as one list: the same name with the same numbers
    is one line, the fuller one, and a name without its strength is left out when the same name
    was read with one."""
    kept: dict[tuple[str, frozenset[str]], str] = {}
    for line in (line for text in readings for line in text_lines(text)):
        key = (brand_letters(line), _numbers(line))
        if len(line) > len(kept.get(key, "")):
            kept[key] = line
    with_numbers = {brand for brand, numbers in kept if numbers}
    return "\n".join(
        line for (brand, numbers), line in kept.items() if numbers or brand not in with_numbers
    )


@dataclass(frozen=True, slots=True)
class CandidateIngredient:
    name: str
    strength: str | None  # as the registry states it
    unit: str | None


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
    # it has every amount of the strength written: what shows that a number is no dose
    same_strength: bool = False
    # What tells apart the products that share a name, for the person who picks one: 2,600 of the
    # 9,291 listed products share theirs with one of another strength or form (six are "ZOVIRAX")
    ingredients: tuple[CandidateIngredient, ...] = ()
    dosage_form_ar: str | None = None
    dosage_form_en: str | None = None
    # offered because people who scanned the same misread name chose this brand, not because the
    # name read is near it
    from_people: bool = False


class LineConfidence(StrEnum):
    CONFIDENT = "confident"
    UNCERTAIN = "uncertain"


def fitting(candidates: tuple[MatchCandidate, ...], min_score: float) -> tuple[MatchCandidate, ...]:
    """The candidates that what was read may name: found by their name, with the strength and form
    written."""
    return tuple(
        c
        for c in candidates
        if c.score >= min_score and not (c.by_ingredient or c.strength_differs or c.form_differs)
    )


def assess(
    candidates: tuple[MatchCandidate, ...], min_score: float, *, read_once: bool = False
) -> LineConfidence:
    """Confident only when a candidate found by its name, with the strength and form written,
    reaches `min_score`. A name only one of two readers read never is, whatever it matches: one
    reader wrote "Motilium" for a handwritten "Mobitil", and Motilium is a real medicine."""
    if read_once or not fitting(candidates, min_score):
        return LineConfidence.UNCERTAIN
    return LineConfidence.CONFIDENT


def _named(line: ExtractedLine, candidate: MatchCandidate) -> bool:
    """Whether the name written may mean this product: its own name starts with it ("Panadol" and
    "PANADOL EXTRA TAB"). What the registry states of the product counts in neither, so a name that
    is only an ingredient may mean every product with it."""
    stated = stated_words(
        *(ingredient.name for ingredient in candidate.ingredients),
        candidate.dosage_form_en,
        candidate.dosage_form_ar,
    )
    written = brand_letters(without_stated(line.name, stated))
    names = (candidate.trade_name_en, candidate.trade_name_ar)
    return any(
        brand_letters(without_stated(name, stated)).startswith(written) for name in names if name
    )


def leaves_one(
    line: ExtractedLine, candidates: tuple[MatchCandidate, ...], min_score: float
) -> bool:
    """Whether what was read leaves one registered product, so that nothing is left to choose. A
    name without its strength leaves every product whose name starts with it. A strength without
    its form leaves the forms: the only Lasix of 20 mg in the registry is an ampoule, and the line
    may mean tablets that are not registered."""
    fits = fitting(candidates, min_score)
    if len(fits) != 1:
        return False
    (only,) = fits
    others = [c for c in candidates if c is not only and _named(line, c)]
    if not others:
        return True
    if any(c.by_ingredient and not (c.strength_differs or c.form_differs) for c in others):
        return False  # the name is an ingredient's, and another product has it too
    same_form = all(c.dosage_form_en == only.dosage_form_en for c in others)
    return only.same_strength and (same_form or line.form is not None)


def of_that_name(
    line: ExtractedLine, candidates: tuple[MatchCandidate, ...], closest: int
) -> tuple[MatchCandidate, ...]:
    """What a person picks from when a sure name does not say which product: the closest ones and
    every other product the name may mean."""
    return tuple(c for i, c in enumerate(candidates) if i < closest or _named(line, c))


# a number that ends a name, unless it belongs to the letter before it ("Vitamin B 12")
_LAST_NUMBER = re.compile(rf"(?<!\s\w)\s+{_NUMBER}(?:\s*/\s*{_NUMBER})*$")


def without_a_doubtful_number(
    line: ExtractedLine, candidates: tuple[MatchCandidate, ...], min_score: float
) -> ExtractedLine:
    """A prescription's line without a number that may be its dose. Insulin is prescribed as
    "Lantus 20" or "Lantus 20 IU", never with its strength, so a number without a weight is shown
    only when a registered product of that name has that strength ("Euthyrox 50")."""
    if line.strength and _WEIGHED.search(line.strength):
        return line
    name = _LAST_NUMBER.sub("", line.name)
    if (name, None) == (line.name, line.strength):
        return line  # no number at all
    if any(c.same_strength and not c.by_ingredient and c.score >= min_score for c in candidates):
        return line
    cut = replace(line, name=name, strength=None)
    return replace(cut, raw_text=cut.query())


@dataclass(frozen=True, slots=True)
class LineResult:
    line: ExtractedLine
    candidates: tuple[MatchCandidate, ...]
    dose: str | None  # UNCLEAR_DOSE on prescriptions, None on boxes; never a read value
    needs_review: bool = True  # always true: a person confirms every line
    confidence: LineConfidence = LineConfidence.UNCERTAIN  # the safe default
    # The name is sure and what was read leaves one product (`leaves_one`), so confirming the line
    # may take it. "Augmentin" alone is a sure name of nine products: the person says which.
    one_match: bool = False


@dataclass(frozen=True, slots=True)
class ScanResult:
    kind: ScanKind
    lines: tuple[LineResult, ...]

    @property
    def status(self) -> str:
        return "needs_review" if self.lines else "nothing_read"
