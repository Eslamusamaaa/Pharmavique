"""A scan in two stages: the text reader only extracts, the identifier finds the medicines with the
registry search, and the identifier's answer is checked against the text and the search."""

from collections.abc import Sequence
from typing import ClassVar

from pharmavique.recognition.application.extract import ExtractThenIdentify
from pharmavique.recognition.application.ports import CandidateFinder
from pharmavique.recognition.domain.scans import (
    ExtractedLine,
    IdentifiedMedicine,
    MatchCandidate,
    ScanKind,
)

TEXT = "Augmentn\n1 g film-coated tablets\nGlaxoSmithKline\nBatch 2231"


class Reader:
    name = "reader"

    def __init__(self, text: str) -> None:
        self.text = text

    async def read_text(self, image: bytes, media_type: str, kind: ScanKind) -> str:
        return self.text


class Finder:
    """A registry with a few products; the score is a crude prefix match for the tests."""

    def __init__(self, names: Sequence[str] = ("AUGMENTIN 1 G TAB", "PANADOL EXTRA TAB")) -> None:
        self.names = names
        self.queries: list[str] = []

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        self.queries.append(query)
        word = query.split()[0].upper()[:6]
        return [
            MatchCandidate(f"r{i}", None, name, 0.95)
            for i, name in enumerate(self.names)
            if name.startswith(word)
        ][:limit]


class Identifier:
    def __init__(self, answer: list[IdentifiedMedicine] | Exception, search_for: str = "") -> None:
        self.answer = answer
        self.search_for = search_for
        self.seen_text = ""

    async def identify(
        self, text: str, kind: ScanKind, search: CandidateFinder
    ) -> list[IdentifiedMedicine]:
        self.seen_text = text
        if self.search_for:
            await search.find(self.search_for, 5)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


async def read(identifier: Identifier | None, kind: ScanKind = ScanKind.BOX) -> list[ExtractedLine]:
    scan = ExtractThenIdentify(Reader(TEXT), identifier, Finder())
    return await scan.read(b"IMG", "image/png", kind)


async def test_the_identifier_gets_the_whole_text_and_its_registry_spelling_is_kept() -> None:
    identifier = Identifier(
        [IdentifiedMedicine("Augmentn", "AUGMENTIN", "1 g", "film-coated tablets")],
        search_for="Augmentin 1 g",
    )

    (line,) = await read(identifier)

    assert identifier.seen_text == TEXT
    assert (line.raw_text, line.name, line.strength, line.form) == (
        "Augmentn",
        "AUGMENTIN",
        "1 g",
        "film-coated tablets",
    )


async def test_a_medicine_that_is_not_in_the_text_is_dropped() -> None:
    identifier = Identifier(
        [
            IdentifiedMedicine("Augmentn", "AUGMENTIN", None, None),
            IdentifiedMedicine("Panadol Extra", "PANADOL EXTRA", None, None),  # never on the photo
        ],
        search_for="Augmentin",
    )

    lines = await read(identifier)

    assert [line.name for line in lines] == ["AUGMENTIN"]


async def test_a_name_change_the_registry_search_did_not_return_falls_back_to_the_read_name() -> (
    None
):
    # no search was made, so "AUGMENTIN" is the model's guess: the read text is kept
    identifier = Identifier([IdentifiedMedicine("Augmentn", "AUGMENTIN", None, None)])

    (line,) = await read(identifier)

    assert line.name == "Augmentn"


async def test_a_strength_that_is_not_in_the_text_is_not_kept() -> None:
    identifier = Identifier(
        [IdentifiedMedicine("Augmentn", "AUGMENTIN", "625 mg", None)], search_for="Augmentin"
    )

    (line,) = await read(identifier)

    assert line.strength is None


async def test_a_prescription_line_never_shows_the_written_line_which_can_hold_a_dose() -> None:
    scan = ExtractThenIdentify(
        Reader("Rx\nAugmentn 1 g 1x2 for 7 days"),
        Identifier(
            [IdentifiedMedicine("Augmentn 1 g 1x2 for 7 days", "AUGMENTIN", "1 g", None)],
            search_for="Augmentin",
        ),
        Finder(),
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert line.raw_text == "AUGMENTIN 1 g"
    assert "1x2" not in line.raw_text


async def test_without_an_identifier_each_line_is_searched_and_only_strong_matches_stay() -> None:
    lines = await read(None)

    # the misread name still matches strongly; company, form and batch lines match nothing
    assert [line.name for line in lines] == ["Augmentn"]
    scan = ExtractThenIdentify(Reader("Panadol Extra\nBatch 12"), None, Finder())
    (line,) = await scan.read(b"IMG", "image/png", ScanKind.BOX)
    assert line.name == "Panadol Extra"


async def test_a_failing_identifier_falls_back_to_the_plain_search() -> None:
    scan = ExtractThenIdentify(
        Reader("Panadol Extra\nBatch 12"), Identifier(RuntimeError("model down")), Finder()
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.BOX)

    assert line.name == "Panadol Extra"


async def test_no_text_on_the_image_gives_no_lines_and_asks_no_model() -> None:
    identifier = Identifier([])
    scan = ExtractThenIdentify(Reader("  \n "), identifier, Finder())

    assert await scan.read(b"IMG", "image/png", ScanKind.BOX) == []
    assert identifier.seen_text == ""


class WrittenFinder:
    """Like the registry search: a product's name and strength alone match strongly, the same name
    inside a longer line (its number and dose around it) only weakly."""

    KNOWN: ClassVar[dict[str, str]] = {
        "augmentin 1 g": "AUGMENTIN 1 G TAB",
        "panadol 500 mg": "PANADOL 500 MG TAB",
        "بنادول ٥٠٠ ملغ": "PANADOL 500 MG TAB",  # noqa: RUF001
    }

    def __init__(self) -> None:
        self.queries: list[str] = []

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        self.queries.append(query)
        for written, name in self.KNOWN.items():
            if query.lower() == written:
                return [MatchCandidate("r1", None, name, 0.95)]
            if written in query.lower():
                return [MatchCandidate("r1", None, name, 0.6)]
        return []


async def test_a_failing_identifier_still_finds_numbered_prescription_lines_with_their_dose() -> (
    None
):
    text = (
        "AL-NOKHBA CLINIC\n1. Augmentin 1 g tab 1 x 2 for 7 days\n"
        "2) Panadol 500 mg tab 1 tab when needed\n٣- بنادول ٥٠٠ ملغ حبة عند اللزوم\nDr. Khalid"  # noqa: RUF001
    )
    finder = WrittenFinder()
    scan = ExtractThenIdentify(Reader(text), Identifier(TimeoutError()), finder)

    lines = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert [line.name for line in lines] == [
        "AUGMENTIN 1 G TAB",
        "PANADOL 500 MG TAB",
        "PANADOL 500 MG TAB",
    ]
    # what follows the strength is the dose: it is never what the registry is searched with
    assert not any("days" in q or "needed" in q or "اللزوم" in q for q in finder.queries)


async def test_without_an_identifier_a_box_line_is_searched_up_to_its_strength() -> None:
    scan = ExtractThenIdentify(
        Reader("Panadol 500 mg film-coated tablets 24 tablets"), None, WrittenFinder()
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.BOX)

    assert line.raw_text == "Panadol 500 mg film-coated tablets 24 tablets"
    assert line.name == "Panadol 500 mg"


AMOXIL_125 = "AMOXIL POWDER FOR ORAL SUSPENSION 125MG-5ML"
AMOXIL_LINE = "Amoxil 250mg/5ml susp 5ml tds x 5/7"


async def test_a_registry_name_with_another_strength_than_the_one_written_is_not_kept() -> None:
    # QA 2026-12-02: "Amoxil 250mg/5ml" was named as the 125 mg/5 ml suspension, marked confident
    scan = ExtractThenIdentify(
        Reader(f"Rx\n{AMOXIL_LINE}"),
        Identifier(
            [IdentifiedMedicine(AMOXIL_LINE, AMOXIL_125, None, "suspension")], search_for="Amoxil"
        ),
        Finder((AMOXIL_125, "AMOXIL POWDER FOR ORAL SUSPENSION FORTE 250MG-5ML")),
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert "125" not in line.name
    assert line.name == "Amoxil 250mg/5ml"
    assert "tds" not in line.raw_text  # never the written line, which holds the dose


async def test_a_name_change_the_registry_did_not_return_keeps_only_the_written_name_part() -> None:
    scan = ExtractThenIdentify(
        Reader(f"Rx\n{AMOXIL_LINE}"),
        Identifier([IdentifiedMedicine(AMOXIL_LINE, "Amoxicillin suspension", None, None)]),
        Finder(),
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert line.name == "Amoxil 250mg/5ml"
    assert "tds" not in line.raw_text


async def test_without_a_usable_answer_from_the_identifier_the_plain_search_still_answers() -> None:
    # QA 2026-12-02: a photographed prescription came back "nothing read" though its text was read
    text = "AL-NOKHBA CLINIC\n1. Augmentin 1 g tab 1 x 2 for 7 days"
    for answer in ([], [IdentifiedMedicine("Zinnat 500 mg", "ZINNAT", None, None)]):
        scan = ExtractThenIdentify(Reader(text), Identifier(answer), WrittenFinder())

        lines = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

        assert [line.name for line in lines] == ["AUGMENTIN 1 G TAB"]


async def test_the_plain_search_never_names_a_product_of_another_strength() -> None:
    other = MatchCandidate("r1", None, AMOXIL_125, 0.95, strength_differs=True)

    class OtherStrength:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return [other]

    scan = ExtractThenIdentify(Reader(f"Rx\n{AMOXIL_LINE}"), None, OtherStrength())

    assert await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION) == []
