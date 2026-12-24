"""Scanning a box or a prescription: read lines, find registry candidates, never guess a dose."""

import re
import time
from dataclasses import replace

import pytest

from pharmavique.recognition.application.scan import MAX_IMAGE_BYTES, ScanImage
from pharmavique.recognition.domain.scans import (
    DEFAULT_MIN_SCORE,
    UNCLEAR_DOSE,
    CandidateIngredient,
    ExtractedLine,
    LineConfidence,
    LineResult,
    MatchCandidate,
    ScanKind,
    assess,
    is_strength,
    name_part,
    one_list,
    split_strength,
    written_in,
)


class FakeReader:
    def __init__(self, lines: list[ExtractedLine]) -> None:
        self.lines = lines
        self.seen: list[tuple[int, str, ScanKind]] = []

    async def read(self, image: bytes, media_type: str, kind: ScanKind) -> list[ExtractedLine]:
        self.seen.append((len(image), media_type, kind))
        return self.lines


class FakeFinder:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        self.queries.append(query)
        if "بنادول" in query or "PANADOL" in query.upper():
            return [MatchCandidate("1-1", "بانادول اكسترا", "PANADOL EXTRA TAB", 0.8)]
        return []


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100


async def test_a_prescription_line_gets_candidates_and_an_unclear_dose() -> None:
    reader = FakeReader(
        [ExtractedLine("Panadol Extra 500mg tab", "Panadol Extra", "500 mg", "tab")]
    )
    finder = FakeFinder()

    result = await ScanImage(reader, finder).run(PNG, "image/png", ScanKind.PRESCRIPTION)

    (line,) = result.lines
    assert line.candidates[0].register_number == "1-1"
    assert line.dose == UNCLEAR_DOSE
    assert line.needs_review is True
    assert result.status == "needs_review"
    assert finder.queries == ["Panadol Extra 500 mg tab"]  # the form read is compared too


async def test_a_box_has_no_dose_field() -> None:
    reader = FakeReader([ExtractedLine("PANADOL EXTRA", "PANADOL EXTRA", None, None)])

    result = await ScanImage(reader, FakeFinder()).run(PNG, "image/png", ScanKind.BOX)

    assert result.lines[0].dose is None
    assert result.lines[0].needs_review is True


async def test_an_unreadable_image_says_so() -> None:
    result = await ScanImage(FakeReader([]), FakeFinder()).run(PNG, "image/png", ScanKind.BOX)

    assert result.status == "nothing_read"
    assert result.lines == ()


async def test_lines_without_a_name_are_dropped_and_their_number_is_capped() -> None:
    lines = [ExtractedLine("x", "", None, None)] + [
        ExtractedLine(f"line {i}", f"name {i}", None, None) for i in range(40)
    ]

    result = await ScanImage(FakeReader(lines), FakeFinder()).run(PNG, "image/png", ScanKind.BOX)

    assert len(result.lines) == 15


@pytest.mark.parametrize(
    ("image", "media_type"),
    [(b"", "image/png"), (PNG, "application/pdf"), (b"0" * (MAX_IMAGE_BYTES + 1), "image/jpeg")],
)
async def test_bad_images_are_refused_before_any_model_call(image: bytes, media_type: str) -> None:
    reader = FakeReader([])

    with pytest.raises(ValueError, match="image"):
        await ScanImage(reader, FakeFinder()).run(image, media_type, ScanKind.BOX)
    assert reader.seen == []


async def test_a_shelf_lists_each_distinct_box_once_and_leaves_every_one_for_review() -> None:
    reader = FakeReader(
        [
            ExtractedLine("Panadol Extra 500", "Panadol Extra", "500 mg", None),
            ExtractedLine("panadol extra", "PANADOL EXTRA", "500 mg", None),  # the same box again
            ExtractedLine("Brufen 400", "Brufen", "400 mg", None),
        ]
    )

    result = await ScanImage(reader, FakeFinder()).run(PNG, "image/png", ScanKind.SHELF)

    assert [line.line.name for line in result.lines] == ["Panadol Extra", "Brufen"]
    assert all(line.needs_review for line in result.lines)
    assert all(line.dose is None for line in result.lines)  # no dose is ever read from a shelf
    assert reader.seen[0][2] is ScanKind.SHELF


async def test_a_shelf_may_hold_more_boxes_than_a_single_box_scan_but_not_without_limit() -> None:
    from pharmavique.recognition.domain.scans import MAX_SHELF_LINES

    reader = FakeReader(
        [ExtractedLine(f"Drug{i}", f"Drug{i}", None, None) for i in range(MAX_SHELF_LINES + 10)]
    )
    result = await ScanImage(reader, FakeFinder()).run(PNG, "image/png", ScanKind.SHELF)
    assert len(result.lines) == MAX_SHELF_LINES


async def test_the_same_name_with_another_strength_is_another_box() -> None:
    reader = FakeReader(
        [
            ExtractedLine("Brufen 400", "Brufen", "400 mg", None),
            ExtractedLine("Brufen 600", "Brufen", "600 mg", None),
        ]
    )
    result = await ScanImage(reader, FakeFinder()).run(PNG, "image/png", ScanKind.SHELF)
    assert len(result.lines) == 2


# ---- confidence: ask the person instead of guessing --------------------------------------------


def candidate(score: float) -> MatchCandidate:
    return MatchCandidate("1-1", "بانادول", "PANADOL", score)


def test_no_candidate_is_never_confident() -> None:
    assert assess((), 0.0) is LineConfidence.UNCERTAIN


def test_a_name_that_matches_almost_exactly_is_confident() -> None:
    assert assess((candidate(0.95), candidate(0.5)), 0.9) is LineConfidence.CONFIDENT


def test_a_weak_name_match_is_uncertain() -> None:
    assert assess((candidate(0.7),), 0.9) is LineConfidence.UNCERTAIN


def test_the_threshold_itself_counts_as_confident() -> None:
    assert assess((candidate(0.9),), 0.9) is LineConfidence.CONFIDENT


async def test_each_line_says_whether_the_name_was_matched_with_confidence() -> None:
    class Finder:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return [candidate(0.97 if "Panadol" in query else 0.4)]

    reader = FakeReader(
        [
            ExtractedLine("Panadol", "Panadol", None, None),
            ExtractedLine("Zorvex", "Zorvex", None, None),
        ]
    )

    result = await ScanImage(reader, Finder(), min_score=0.9).run(PNG, "image/png", ScanKind.BOX)

    assert [r.confidence for r in result.lines] == [
        LineConfidence.CONFIDENT,
        LineConfidence.UNCERTAIN,
    ]
    assert all(r.needs_review for r in result.lines)  # confident or not, a person confirms


async def test_without_a_threshold_given_the_default_is_used() -> None:
    class Finder:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return [candidate(DEFAULT_MIN_SCORE - 0.01)]

    result = await ScanImage(FakeReader([ExtractedLine("x", "Panadol", None, None)]), Finder()).run(
        PNG, "image/png", ScanKind.BOX
    )

    assert result.lines[0].confidence is LineConfidence.UNCERTAIN


def test_a_candidate_found_only_by_its_ingredient_never_makes_a_line_confident() -> None:
    from pharmavique.recognition.domain.scans import LineConfidence, MatchCandidate, assess

    ingredient = MatchCandidate("r1", None, "PROPESS 10MG VAGINAL DELIVERY SYSTEM", 0.9, True)
    name = MatchCandidate("r2", None, "PROSTIN E2 0.5ML I.V.AMP", 0.95)

    assert assess((ingredient,), 0.9) is LineConfidence.UNCERTAIN
    assert assess((ingredient, name), 0.9) is LineConfidence.CONFIDENT


def test_a_candidate_of_another_strength_than_the_one_written_never_makes_a_line_confident() -> (
    None
):
    other = MatchCandidate("r1", None, "AMOXIL ... 125MG-5ML", 1.0, strength_differs=True)
    written = MatchCandidate("r2", None, "AMOXIL ... FORTE 250MG-5ML", 0.95)

    assert assess((other,), 0.9) is LineConfidence.UNCERTAIN
    assert assess((other, written), 0.9) is LineConfidence.CONFIDENT


def test_a_candidate_of_another_form_than_the_one_written_never_makes_a_line_confident() -> None:
    injection = MatchCandidate("r1", None, "VENTOLIN 0.5MG/ML INJ", 1.0, form_differs=True)
    inhaler = MatchCandidate("r2", None, "VENTOLIN EVOHALER", 0.95)

    assert assess((injection,), 0.9) is LineConfidence.UNCERTAIN
    assert assess((injection, inhaler), 0.9) is LineConfidence.CONFIDENT


def test_the_registry_is_searched_with_the_form_read_too() -> None:
    line = ExtractedLine("Ventolin inh 2 puffs", "Ventolin", None, "inhaler")

    assert line.query() == "Ventolin inhaler"
    assert ExtractedLine("x", "Panadol", "500 mg", None).query() == "Panadol 500 mg"


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("1. Augmentin 1 g tab 1 x 2 for 7 days", "Augmentin 1 g"),
        ("Ventolin inh 2 puffs prn", "Ventolin inh"),  # no strength: up to the dose
        ("Zyrtec syrup OD", "Zyrtec syrup"),
        ("زيرتك حبة قبل النوم", "زيرتك"),
        ("Panadol Extra", "Panadol Extra"),
        ("Vitamin D3", "Vitamin D3"),
        ("Omega 3", "Omega 3"),  # a number at the end is part of the name or its strength
        ("Panadol 500", "Panadol 500"),
        ("One-Alpha 0,25 \u03bcg caps 1x1", "One-Alpha 0,25 \u03bcg"),
        # every amount of a combination, however it is written
        ("Losanta Diu 50mg + 12.5mg Tablet", "Losanta Diu 50mg + 12.5mg"),
        ("Co-Diovan 160/12.5 mg tab 1x1", "Co-Diovan 160/12.5 mg"),
        ("Augmentin 875/125 mg 1x2", "Augmentin 875/125 mg"),
        ("Dorofen 500-50 mg cap od", "Dorofen 500-50 mg"),
        ("Exforge HCT 5mg/160mg/12.5mg od", "Exforge HCT 5mg/160mg/12.5mg"),
        ("Seretide 50/250 mcg 1x2", "Seretide 50/250 mcg"),
        ("Zantac 50 mg/2 ml amp", "Zantac 50 mg/2 ml"),
        # a strength whose unit was left out, then the dose
        ("Nexium 40 1x1", "Nexium 40"),
        ("Clexane 40 sc daily", "Clexane 40"),
        ("Dolo 650 SOS", "Dolo 650"),
        ("Amaryl 2 1x1", "Amaryl 2"),
        ("Concor 2.5 od", "Concor 2.5"),
        ("Seretide 50/250 1x2", "Seretide 50/250"),
        ("Coversyl 5/1.25 od", "Coversyl 5/1.25"),
        ("Vitamin B 12 1000 mcg amp", "Vitamin B 12 1000 mcg"),
        # doses as doctors write them, most of them from real handwritten prescriptions
        ("Nodosis 1BD", "Nodosis"),
        ("Autrin 10D", "Autrin"),  # "1 OD" as the reader wrote it
        ("Flagyl 1x3", "Flagyl"),
        ("Flagyl 1\u00d73", "Flagyl"),
        ("Pan-D 1-0-1 x 5 days", "Pan-D"),
        ("Zinnat x 5 days", "Zinnat"),
        ("Brufen \u00bd tab", "Brufen"),
        ("زيثروماكس \u0662+\u0661 مرتين", "زيثروماكس"),
        ("Panadol 2 tabs 500 mg", "Panadol"),  # the count comes first
        ("Amoxil susp 5 ml tds", "Amoxil susp"),  # a volume is no strength
        ("Lantus 20 units at night", "Lantus"),
        ("500 mg Panadol 1x3", "500 mg Panadol"),  # the strength comes first
    ],
)
def test_the_name_part_of_a_prescribed_line_never_holds_its_dose(line: str, name: str) -> None:
    assert name_part(line, ScanKind.PRESCRIPTION) == name


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("Omega 3 Fish Oil", "Omega 3 Fish Oil"),
        ("Vitamin B 12 tablets", "Vitamin B 12 tablets"),
        ("Centrum Silver 50 Plus", "Centrum Silver 50 Plus"),
        ("0.9% Sodium Chloride", "0.9% Sodium Chloride"),  # "0." is no list number
        ("Nurofen 200mg 16 tablets", "Nurofen 200mg"),  # what follows is the form and the pack
    ],
)
def test_a_box_holds_no_dose_so_its_name_keeps_its_numbers(line: str, name: str) -> None:
    assert name_part(line, ScanKind.BOX) == name
    assert name_part(line, ScanKind.SHELF) == name


@pytest.mark.parametrize(
    "row",
    [
        pytest.param(" / ".join("1" * 20), id="slashes"),
        pytest.param(" - ".join("1" * 20), id="dashes"),
        pytest.param(" + ".join("1" * 20), id="pluses"),
        pytest.param("1" * 3000, id="one long number"),
        pytest.param("1-" * 1500, id="no end"),
    ],
)
def test_a_long_row_of_numbers_never_keeps_the_api_busy(row: str) -> None:
    """A reader may copy a table, or repeat itself without an end. With spaces around the marks each
    number once doubled the work: 20 took a second, 30 would have taken twenty minutes, and the API
    answers nobody meanwhile."""
    started = time.perf_counter()
    name, strength = split_strength(name_part(f"Augmentin {row}", ScanKind.SHELF))
    assert time.perf_counter() - started < 0.5
    assert name.startswith("Augmentin 1")
    assert strength is None


@pytest.mark.parametrize(
    ("amount", "line", "strength"),
    [
        ("625mg", "Tab. Augmentin 625mg", True),
        ("5%", "Zovirax 5% cream", True),
        ("250mg/5ml", "Amoxil 250mg/5ml susp 5ml tds", True),
        ("160/12.5 mg", "Co-Diovan 160/12.5 mg od", True),
        ("50", "Euthyrox 50 1x1", True),
        ("40", "Lasix 40 OD", True),
        ("400", "Novirus 400 T", True),
        ("50/250", "Seretide 50/250 1x2", True),
        ("5/1.25", "Coversyl 5/1.25 od", True),
        ("0.25", "One-Alpha 0.25 caps", True),
        ("0,25", "One-Alpha 0,25 caps", True),
        ("2.5", "Concor 2.5 tab od", True),
        ("2", "Amaryl 2 1x1", True),
        ("5", "Concor 5", True),
        ("\u0665\u0660\u0660", "زيثروماكس \u0665\u0660\u0660 حبة يوميا", True),
        # what follows says how many or how often
        ("1BD", "Nodosis 1BD", False),
        ("1", "Nodosis 1BD", False),
        ("10D", "Autrin 10D", False),
        ("10", "Autrin 10D", False),
        ("1", "Amoxicillin 1 cap 3x a day", False),
        ("3x", "Amoxicillin 1 cap 3x a day", False),
        ("1.5", "Panadol 1.5 tab", False),
        ("2 puffs", "Ventolin inh 2 puffs prn", False),
        ("2", "Ventolin inh 2 puffs prn", False),
        ("5 ml", "Amoxil susp 5 ml tds", False),
        ("5", "Amoxil susp 5 ml tds", False),
        ("1-0-1", "Pan-D 1-0-1", False),
        ("1", "Flagyl 1x3", False),
        ("3", "Flagyl 1x3", False),
        ("7", "Zinnat for 7 days", False),
        ("5/7", "Zinnat x 5/7", False),
        ("20", "Lantus 20 units at night", False),
        ("\u0662", "زيرتك \u0662 حبة", False),
        ("40", "Lasix", False),  # not on the line at all
    ],
)
def test_a_dose_is_never_taken_for_a_strength(amount: str, line: str, strength: bool) -> None:
    assert is_strength(amount, line) is strength


# ---- a prescribed number that may be a dose is shown only when the registry has that strength ----


class Registry:
    """Products by name, each with the amounts its strength states."""

    def __init__(self, products: dict[str, set[str]], score: float = 0.95) -> None:
        self.products = products
        self.score = score

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        numbers = set(re.findall(r"\d+", query))
        return [
            MatchCandidate(
                name,
                None,
                name,
                self.score,
                strength_differs=not numbers <= stated,
                same_strength=numbers <= stated,
            )
            for name, stated in self.products.items()
        ]


def prescribed(name: str, strength: str | None = None, form: str | None = None) -> ExtractedLine:
    raw = " ".join(part for part in (name, strength, form) if part)
    return ExtractedLine(raw, name, strength, form)


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        # insulin is written with its dose, never with its strength (100 units in every ml)
        (prescribed("Lantus", "20"), "Lantus"),
        (prescribed("Lantus", "20 IU"), "Lantus"),
        (prescribed("Lantus", "20 وحدة", "pen"), "Lantus pen"),
        (prescribed("Lantus 20"), "Lantus"),
        (prescribed("Lantus", "100 IU"), "Lantus 100 IU"),
        (prescribed("Lantus", "15 mg"), "Lantus 15 mg"),  # a weight is a strength as written
        (prescribed("Lantus"), "Lantus"),
        (prescribed("Vitamin B 12"), "Vitamin B 12"),  # part of the name
    ],
)
async def test_a_number_that_may_be_a_dose_is_not_shown(line: ExtractedLine, shown: str) -> None:
    scan = ScanImage(FakeReader([line]), Registry({"LANTUS 100 IU/ML": {"100"}}))

    (result,) = (await scan.run(PNG, "image/png", ScanKind.PRESCRIPTION)).lines

    assert result.line.raw_text == shown
    assert " ".join(p for p in (result.line.name, result.line.strength) if p) in shown


async def test_a_strength_without_its_unit_is_shown_when_the_registry_has_it() -> None:
    line = prescribed("Euthyrox", "50")

    async def strength(registry: Registry) -> str | None:
        scan = ScanImage(FakeReader([line]), registry)
        return (await scan.run(PNG, "image/png", ScanKind.PRESCRIPTION)).lines[0].line.strength

    assert (
        await strength(Registry({"EUTHYROX 50 MCG": {"50"}, "EUTHYROX 100 MCG": {"100"}})) == "50"
    )
    assert await strength(Registry({"EUTHYROX 100 MCG": {"100"}})) is None
    # another product that only looks like it proves nothing
    assert await strength(Registry({"EUTHANOL 50 MG": {"50"}}, score=0.6)) is None


async def test_a_box_keeps_its_strength_whatever_the_registry_has() -> None:
    line = ExtractedLine("LANTUS 20", "LANTUS", "20", None)

    for kind in (ScanKind.BOX, ScanKind.SHELF):
        scan = ScanImage(FakeReader([line]), Registry({"LANTUS 100 IU/ML": {"100"}}))
        assert (await scan.run(PNG, "image/png", kind)).lines[0].line == line


# ---- one press may confirm a product only when nothing is left to choose ------------------------


def registered(
    name: str,
    score: float = 0.95,
    form: str = "Tablet",
    same_strength: bool = False,
    strength_differs: bool = False,
    form_differs: bool = False,
) -> MatchCandidate:
    return MatchCandidate(
        name,
        None,
        name,
        score,
        same_strength=same_strength,
        strength_differs=strength_differs,
        form_differs=form_differs,
        dosage_form_en=form,
    )


def of(ingredient: str, candidate: MatchCandidate) -> MatchCandidate:
    return replace(candidate, ingredients=(CandidateIngredient(ingredient, None, None),))


AMPOULE = "Solution for injection"
CREAM = registered("ZOVIRAX", 1.0, "Cream")
TRETINOIN = of("TRETINOIN", registered("Tretinoin Dawaa Health", 0.9, "Cream"))
AVOTIN = of("TRETINOIN", replace(registered("AVOTIN- A", 0.9, "Cream"), by_ingredient=True))


@pytest.mark.parametrize(
    ("line", "found", "one"),
    [
        # the strength leaves one of two tablets
        (
            prescribed("Crestor", "10 mg"),
            (
                registered("CRESTOR 10 MG FILM COATED TABLETS", same_strength=True),
                registered("CRESTOR 20 MG FILM COATED TABLETS", strength_differs=True),
            ),
            True,
        ),
        # the only Lasix of 20 mg is an ampoule, and nothing says that an ampoule was meant
        (
            prescribed("Lasix", "20mg"),
            (
                registered("LASIX AMP 20MG-2ML", form=AMPOULE, same_strength=True),
                registered("LASIX TAB 40 MG", strength_differs=True),
            ),
            False,
        ),
        (
            prescribed("Lasix", "20mg", "amp"),
            (
                registered("LASIX AMP 20MG-2ML", form=AMPOULE, same_strength=True),
                registered("LASIX TAB 40 MG", strength_differs=True, form_differs=True),
            ),
            True,
        ),
        # no strength: any product of the name may be meant, however low a longer name scores
        (
            prescribed("Nurofen"),
            (
                registered("NUROFEN 200MG TAB", 1.0),
                registered("NUROFEN 400 DOUBLE STRENGTH TABLET", 0.33),
            ),
            False,
        ),
        (
            prescribed("Panadol"),
            (
                registered("PANADOL 500 mg film-coated tablet", 1.0),
                registered("PANADOL EXTRA TAB", 0.57),
            ),
            False,
        ),
        # its whole name is written, and no other name starts with it
        (
            prescribed("Panadol Extra"),
            (
                registered("PANADOL EXTRA TAB", 1.0),
                registered("PANADOL EXTEND 665MG F.C. TABLETS", 0.61),
                registered("PANADOL 500 mg film-coated tablet", 0.57),
            ),
            True,
        ),
        # an Arabic line is compared with the Arabic names
        (
            prescribed("بانادول"),
            (
                replace(registered("PANADOL 500 mg", 1.0), trade_name_ar="بانادول 500 ملجم"),
                replace(registered("PANADOL EXTRA TAB", 0.57), trade_name_ar="بانادول اكسترا"),
            ),
            False,
        ),
        # another spelling of the name still finds the other strengths of the same product
        (
            prescribed("Adalat L.A."),
            (registered("ADALAT 30MG LA TAB", 0.95), registered("ADALAT 60MG LA TAB", 0.8)),
            False,
        ),
        (prescribed("Zovirax"), (CREAM, registered("ZOVIRAX", 1.0)), False),
        # the only product of its name
        (
            prescribed("Rennie"),
            (registered("RENNIE TAB", 1.0), registered("RENIS 50MG CAPSULE", 0.3, "Capsule")),
            True,
        ),
        # The ingredient beside the name is no part of it, so "Olfen" may still mean its tablet.
        # The gel alone was offered for the 50 mg read (the registry, 2026-12-24).
        (
            prescribed("Olfen diclofenac sodium", "50 mg"),
            (
                of("DICLOFENAC SODIUM", registered("OLFEN", form="Gel")),
                of("DICLOFENAC SODIUM", registered("OLFEN-50", 0.75, same_strength=True)),
            ),
            False,
        ),
        (
            prescribed("Crestor Rosuvastatin", "10 mg"),
            (
                of("ROSUVASTATIN", registered("CRESTOR 10 MG TABLETS", same_strength=True)),
                of("ROSUVASTATIN", registered("CRESTOR 20 MG TABLETS", strength_differs=True)),
            ),
            True,
        ),
        # only an ingredient: a box of Acretin prints "tretinoin" too, and it is no other product
        (prescribed("Tretinoin", None, "cream"), (TRETINOIN, AVOTIN), False),
        (
            prescribed("Tretinoin", "0.05%", "cream"),
            (replace(TRETINOIN, same_strength=True), replace(AVOTIN, same_strength=True)),
            False,
        ),
        (
            prescribed("Tretinoin", "0.05%", "cream"),
            (replace(TRETINOIN, same_strength=True), replace(AVOTIN, strength_differs=True)),
            True,
        ),
        # the words of its own name that the registry also states as its ingredient still count
        (
            prescribed("Tretinoin Dawaa"),
            (TRETINOIN, replace(TRETINOIN, trade_name_en="Tretinoin Dawaa Forte", score=0.7)),
            False,
        ),
        # what is not sure is never taken
        (prescribed("Zovirax", "800 mg"), (replace(CREAM, strength_differs=True),), False),
        (prescribed("Zovirax", None, "tab"), (replace(CREAM, form_differs=True),), False),
        (prescribed("Zovirax"), (replace(CREAM, by_ingredient=True),), False),
        (prescribed("Zovirax"), (replace(CREAM, score=0.6),), False),
        (prescribed("Zovirax"), (), False),
    ],
)
async def test_one_press_takes_a_product_only_when_what_was_read_leaves_one(
    line: ExtractedLine, found: tuple[MatchCandidate, ...], one: bool
) -> None:
    class Found:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return list(found)

    async def result(line: ExtractedLine) -> LineResult:
        scan = ScanImage(FakeReader([line]), Found())
        return (await scan.run(PNG, "image/png", ScanKind.PRESCRIPTION)).lines[0]

    assert (await result(line)).one_match is one
    # a name only one of two readers wrote is never taken without a choice
    assert (await result(replace(line, read_once=True))).one_match is False


AUGMENTINS = tuple(
    registered(name, 1.0)
    for name in ("AUGMENTIN 228 MG", "AUGMENTIN 375 MG", "AUGMENTIN 457MG", "AUGMENTIN 1 G TAB")
)
OTHER_NAMES = (registered("AUGMEX 1 G", 0.6), registered("AUGPEN", 0.5))


@pytest.mark.parametrize(
    ("line", "found", "offered"),
    [
        # a sure name that does not say which: the right one must be there to pick
        (prescribed("Augmentin"), AUGMENTINS + OTHER_NAMES, AUGMENTINS),
        # one product left: the closest three, as before
        (
            prescribed("Augmentin", "1 g"),
            (
                replace(AUGMENTINS[3], same_strength=True),
                *(replace(c, strength_differs=True) for c in AUGMENTINS[:3]),
            ),
            AUGMENTINS[3:] + AUGMENTINS[:2],
        ),
        # not sure of the name: the closest three
        (prescribed("Augmenti"), tuple(replace(c, score=0.7) for c in AUGMENTINS), AUGMENTINS[:3]),
    ],
)
async def test_every_product_of_a_sure_name_is_offered_when_the_line_does_not_say_which(
    line: ExtractedLine, found: tuple[MatchCandidate, ...], offered: tuple[MatchCandidate, ...]
) -> None:
    class Found:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return list(found[:limit])

    result = await ScanImage(FakeReader([line]), Found()).run(
        PNG, "image/png", ScanKind.PRESCRIPTION
    )

    names = [c.trade_name_en for c in result.lines[0].candidates]
    assert names == [c.trade_name_en for c in offered]


# ---- a name only one of two readers read -------------------------------------------------------


def test_a_name_only_one_reader_read_is_never_confident_whatever_it_matches() -> None:
    exact = MatchCandidate("r1", None, "MOTILIUM 10MG TAB", 1.0)

    assert assess((exact,), 0.9) is LineConfidence.CONFIDENT
    assert assess((exact,), 0.9, read_once=True) is LineConfidence.UNCERTAIN


async def test_a_scan_line_read_by_one_reader_is_left_uncertain() -> None:
    class Finder:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return [candidate(1.0)]

    reader = FakeReader(
        [
            ExtractedLine("Panadol", "Panadol", None, None),
            ExtractedLine("Motilium", "Motilium", None, None, read_once=True),
        ]
    )

    result = await ScanImage(reader, Finder()).run(PNG, "image/png", ScanKind.PRESCRIPTION)

    assert [r.confidence for r in result.lines] == [
        LineConfidence.CONFIDENT,
        LineConfidence.UNCERTAIN,
    ]


@pytest.mark.parametrize(
    ("name", "strength", "line", "written"),
    [
        ("Lamictal 50", None, "Lamictal 50", True),
        ("Lamictal 50", None, "Lamictal 100", False),  # another strength of the brand
        ("LESCOL", "40 mg", "LES COL 40 mg Capsules", True),  # the space is the reader's
        ("Pan-D", "40mg", "Tab. PanD 40mg", True),
        ("Omesar", "10 mg", "Omesar 10 mg film-coated tablets", True),
        ("Omesar Plus", None, "Omesar 20 mg", False),  # another product of the family
        ("Panadol", None, "Panadol ActiFast", True),  # the name is there; which one is asked
        ("Lapravis", "50mg", "Lapravis", False),  # nobody else read the 50
        ("Mykast", "10 mg", "Mykast 8 mg", False),
        ("Quinoflox", None, "Quinoflax", False),
        ("Zithromax", None, "By Zithromax tabs 500mg By Augmentin 625mg", True),
        ("بنادول", "٥٠٠ ملجم", "بنادول 500 ملجم أقراص", True),  # noqa: RUF001
        ("One-Alpha", "0,25 \u00b5g", "One-Alpha 0,25 \u03bcg", True),  # two signs for micro
        ("500 mg", None, "Panadol 500 mg", False),  # no name in it: nothing was confirmed
    ],
)
def test_a_name_counts_as_written_when_one_line_holds_it_and_its_strength(
    name: str, strength: str | None, line: str, written: bool
) -> None:
    assert written_in(f"Some Pharma Co\n{line}\nBatch 77", name, strength) is written


def test_a_strength_on_another_line_does_not_count() -> None:
    assert written_in("Moor\nMykast 10 mg", "Moor", "10 mg") is False


def test_a_name_read_without_its_strength_adds_nothing_to_the_same_name_with_one() -> None:
    first = "Lapravis\nLorin-NSA\nLosec\n312.5mg/5ml"
    second = "LAPRAVIS 30mg\nLapravis 50mg\nLorin NSA 10mg Tablet"

    assert one_list([first, second]).splitlines() == [
        "Losec",
        "312.5mg/5ml",
        "LAPRAVIS 30mg",
        "Lapravis 50mg",
        "Lorin NSA 10mg Tablet",
    ]


def test_two_readings_of_a_shelf_become_one_list() -> None:
    first = "Risek 40\nCALAMOX 457mg/5ml\nLosec"
    second = "RISEK 40 mg\nCalamox 457mg/5ml suspension\nCalamox 156.25mg/5ml\n312.5mg/5ml"

    assert one_list([first, second]).splitlines() == [
        "RISEK 40 mg",
        "Calamox 457mg/5ml suspension",
        "Losec",
        "Calamox 156.25mg/5ml",
        "312.5mg/5ml",
    ]
    assert one_list(["", ""]) == ""
