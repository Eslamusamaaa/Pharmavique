"""A scan in two stages: the text reader only extracts, the identifier finds the medicines with the
registry search, and the identifier's answer is checked against the text and the search."""

from collections.abc import Sequence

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

    async def read_text(self, image: bytes, media_type: str) -> str:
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
