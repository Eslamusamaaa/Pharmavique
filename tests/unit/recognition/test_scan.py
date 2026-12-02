"""Scanning a box or a prescription: read lines, find registry candidates, never guess a dose."""

import pytest

from pharmavique.recognition.application.scan import MAX_IMAGE_BYTES, ScanImage
from pharmavique.recognition.domain.scans import (
    DEFAULT_MIN_SCORE,
    UNCLEAR_DOSE,
    ExtractedLine,
    LineConfidence,
    MatchCandidate,
    ScanKind,
    assess,
    name_part,
    other_strength,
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


@pytest.mark.parametrize(
    ("name", "written", "differs"),
    [
        ("AMOXIL ... 125MG-5ML", "Amoxil 250mg/5ml", True),  # the volume is shared, not the dose
        ("AMOXIL ... FORTE 250MG-5ML", "Amoxil 250mg/5ml", False),
        ("AUGMENTIN 1 G TAB", "Augmentin 1000 mg", False),
        ("AUGMENTIN 1 G TAB", "أوجمنتين ١غم", False),
        ("AUGMENTIN 625 MG TAB", "أوجمنتين ١ غرام", True),  # noqa: RUF001
        ("PANADOL 500 MG TAB", "بانادول ٥٠٠ ملغ", False),  # noqa: RUF001
        ("PANADOL EXTRA TAB", "Panadol 500 mg", False),  # no strength in the name: nothing to say
        ("PANADOL 500 MG TAB", "Panadol", False),
    ],
)
def test_another_strength_is_told_apart_from_the_same_one_written_another_way(
    name: str, written: str, differs: bool
) -> None:
    assert other_strength(name, written) is differs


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
        ("Clexane 40 sc daily", "Clexane"),
        ("زيرتك حبة قبل النوم", "زيرتك"),
        ("Panadol Extra", "Panadol Extra"),
        ("Vitamin D3", "Vitamin D3"),
        ("Omega 3", "Omega 3"),  # a number at the end is part of the name or its strength
        ("Panadol 500", "Panadol 500"),
    ],
)
def test_the_name_part_of_a_written_line_never_holds_its_dose(line: str, name: str) -> None:
    assert name_part(line) == name
