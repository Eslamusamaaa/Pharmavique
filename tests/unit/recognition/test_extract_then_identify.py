"""A scan in two stages: the text reader only extracts, the identifier finds the medicines with the
registry search, and the identifier's answer is checked against the text and the search."""

from collections.abc import Sequence
from typing import ClassVar

import pytest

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


async def test_the_identifier_gets_the_whole_text_and_picks_the_medicine_out_of_it() -> None:
    identifier = Identifier(
        [IdentifiedMedicine("Augmentn", "Augmentn", "1 g", "film-coated tablets")]
    )

    (line,) = await read(identifier)

    assert identifier.seen_text == TEXT
    assert (line.raw_text, line.name, line.strength, line.form) == (
        "Augmentn",
        "Augmentn",
        "1 g",
        "film-coated tablets",
    )


@pytest.mark.parametrize(
    ("written", "answered"),
    [
        # What the model answered for the boxes of real shelves (2026-12-23). The search had
        # returned each of these names, as the closest it has, and each is another medicine.
        ("Musidin", "FUCIDIN 2% CREAM"),
        ("Mecogen", "MEBAGEN"),
        ("Loster", "Losapil"),
        ("CALAMOX 156.25mg/5mL", "CURAM 156.25MG-5ML POWDER FOR SUSP"),
        # the same ingredient under another company's name, which the model knew by itself
        ("Mirabet 25 mg", "BETMIGA 25 mg Prolonged Release Film Coted Tablet"),
        ("Evastin", "AVASTIN 100 solution for infusion"),  # one letter apart: two medicines
        ("Augmentn", "AUGMENTIN"),  # a misread letter too: it is a candidate to confirm
        ("Nexium", "NEXIUM 40MG TAB"),  # a strength nobody wrote
        ("Panadol", "PANADOL EXTRA TAB"),  # a word nobody wrote
    ],
)
@pytest.mark.parametrize("kind", [ScanKind.BOX, ScanKind.PRESCRIPTION])
async def test_the_identifier_never_changes_a_letter_or_a_number_of_the_name(
    kind: ScanKind, written: str, answered: str
) -> None:
    class Nearest:
        """As the registry search: it always has a closest product, however far it is."""

        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return [MatchCandidate("r1", None, answered, 0.3)]

    identifier = Identifier([IdentifiedMedicine(written, answered, None, None)], search_for=written)
    scan = ExtractThenIdentify(Reader(f"Rx\n{written}"), identifier, Nearest())

    (line,) = await scan.read(b"IMG", "image/png", kind)

    assert line.query() == written


@pytest.mark.parametrize(
    ("written", "answered"),
    [
        ("Tab. PanD 40mg 1x1", "PAN-D 40 MG"),
        ("LES COL XL 80 mg", "LESCOL XL 80 MG"),
        ("By Zithromax tabs 500mg By Augmentin 625mg", "AUGMENTIN 625 MG TAB"),
        ("بانادول اكسترا", "بَانادول إكسترا"),
    ],
)
async def test_the_registrys_marks_and_spaces_are_kept_when_the_letters_are_the_same(
    written: str, answered: str
) -> None:
    identifier = Identifier([IdentifiedMedicine(written, answered, None, None)])
    scan = ExtractThenIdentify(Reader(f"Rx\n{written}"), identifier, Finder())

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert line.query() == answered.removesuffix(" TAB")


@pytest.mark.parametrize(
    ("written", "answered", "kept"),
    [
        ("Cosome-E", "EYE DROPS", None),  # the form of the product the model took it for
        ("Augmentin 625", "Tablet", None),
        ("Tab. Augmentin 625", "Tablet", "Tablet"),  # shortened, as doctors write it
        ("Ventolin inh", "inhaler", "inhaler"),
        ("بنادول شراب", "شراب", "شراب"),
    ],
)
async def test_a_form_that_is_not_in_the_text_is_not_kept(
    written: str, answered: str, kept: str | None
) -> None:
    identifier = Identifier([IdentifiedMedicine(written, written, None, answered)])
    scan = ExtractThenIdentify(Reader(f"Rx\n{written}"), identifier, Finder())

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.BOX)

    assert line.form == kept


@pytest.mark.parametrize(
    ("name", "strength"),
    [("Euthyrox 50", "50"), ("Euthyrox", "50"), ("EUTHYROX 50 mcg", "50 mcg"), ("Euthyrox", None)],
)
async def test_the_strength_is_told_once_and_apart_from_the_name(
    name: str, strength: str | None
) -> None:
    # the app shows it on its own line, and "not read" when there is none
    line = "Euthyrox 50 mcg 1x1" if "mcg" in name else "Euthyrox 50 1x1"
    identifier = Identifier([IdentifiedMedicine(line, name, strength, None)])
    scan = ExtractThenIdentify(Reader(f"Rx\n{line}"), identifier, Finder())

    (found,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert found.name.lower() == "euthyrox"
    assert found.strength == strength


async def test_a_dose_the_model_took_for_a_strength_or_a_form_is_never_shown() -> None:
    # real answers for a handwritten prescription (2026-12-23)
    text = "Rx\nNodarin 1BD\nAubini 10D\nPantac 150 bs\nGluphage XR Tab 1x2"
    identifier = Identifier(
        [
            IdentifiedMedicine("Nodarin 1BD", "Nodarin", "1BD", None),
            IdentifiedMedicine("Aubini 10D", "Aubini 10D", None, None),
            IdentifiedMedicine("Pantac 150 bs", "Pantac", "150", None),
            IdentifiedMedicine("Gluphage XR Tab 1x2", "Gluphage XR Tab", None, "Tab 1x2"),
            IdentifiedMedicine("Gluphage XR Tab 1x2", "Gluphage XR Tab", None, "Tab"),
        ]
    )
    scan = ExtractThenIdentify(Reader(text), identifier, Finder())

    lines = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert [(line.raw_text, line.strength, line.form) for line in lines] == [
        ("Nodarin", None, None),
        ("Aubini", None, None),
        ("Pantac 150", "150", None),
        ("Gluphage XR Tab", None, "Tab"),  # the form is told once
        ("Gluphage XR Tab", None, "Tab"),
    ]


async def test_a_medicine_that_is_not_in_the_text_is_dropped() -> None:
    identifier = Identifier(
        [
            IdentifiedMedicine("Augmentn", "Augmentn", None, None),
            IdentifiedMedicine("Panadol Extra", "PANADOL EXTRA", None, None),  # never on the photo
        ],
        search_for="Augmentin",
    )

    lines = await read(identifier)

    assert [line.name for line in lines] == ["Augmentn"]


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

    assert line.raw_text == "Augmentn 1 g"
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

    # as written: a registry name would state a form and maybe a strength nobody wrote
    assert [(line.raw_text, line.name, line.strength) for line in lines] == [
        ("Augmentin 1 g", "Augmentin", "1 g"),
        ("Panadol 500 mg", "Panadol", "500 mg"),
        ("بنادول ٥٠٠ ملغ", "بنادول", "٥٠٠ ملغ"),  # noqa: RUF001
    ]
    # what follows the strength is the dose: it is never what the registry is searched with
    assert not any("days" in q or "needed" in q or "اللزوم" in q for q in finder.queries)


async def test_without_an_identifier_a_box_line_is_searched_up_to_its_strength() -> None:
    scan = ExtractThenIdentify(
        Reader("Panadol 500 mg film-coated tablets 24 tablets"), None, WrittenFinder()
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.BOX)

    assert line.raw_text == "Panadol 500 mg film-coated tablets 24 tablets"
    assert (line.name, line.strength) == ("Panadol", "500 mg")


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

    assert (line.name, line.strength) == ("Amoxil", "250mg/5ml")
    assert line.raw_text == "Amoxil 250mg/5ml suspension"  # never the line that holds the dose


async def test_a_name_change_the_registry_did_not_return_keeps_only_the_written_name_part() -> None:
    scan = ExtractThenIdentify(
        Reader(f"Rx\n{AMOXIL_LINE}"),
        Identifier([IdentifiedMedicine(AMOXIL_LINE, "Amoxicillin suspension", None, None)]),
        Finder(),
    )

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert line.raw_text == "Amoxil 250mg/5ml"


async def test_without_a_usable_answer_from_the_identifier_the_plain_search_still_answers() -> None:
    # QA 2026-12-02: a photographed prescription came back "nothing read" though its text was read
    text = "AL-NOKHBA CLINIC\n1. Augmentin 1 g tab 1 x 2 for 7 days"
    for answer in ([], [IdentifiedMedicine("Zinnat 500 mg", "ZINNAT", None, None)]):
        scan = ExtractThenIdentify(Reader(text), Identifier(answer), WrittenFinder())

        lines = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

        assert [line.raw_text for line in lines] == ["Augmentin 1 g"]


async def test_the_plain_search_names_what_was_written_not_a_product_of_another_strength() -> None:
    other = MatchCandidate("r1", None, AMOXIL_125, 0.95, strength_differs=True)

    class OtherStrength:
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            return [other] if "Amoxil" in query else []

    scan = ExtractThenIdentify(Reader(f"Rx\n{AMOXIL_LINE}"), None, OtherStrength())

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)

    assert (line.raw_text, line.name, line.strength) == ("Amoxil 250mg/5ml", "Amoxil", "250mg/5ml")


# ---- two readers on a prescription or a shelf: a name only one of them read is never sure -------


class Asked:
    """A reader that remembers the kinds it was asked about."""

    def __init__(self, name: str, answer: str | Exception) -> None:
        self.name = name
        self.answer = answer
        self.kinds: list[ScanKind] = []

    async def read_text(self, image: bytes, media_type: str, kind: ScanKind) -> str:
        self.kinds.append(kind)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class EachLine:
    """An identifier that takes every line it gets for a medicine, as written."""

    def __init__(self) -> None:
        self.seen_text = ""

    async def identify(
        self, text: str, kind: ScanKind, search: CandidateFinder
    ) -> list[IdentifiedMedicine]:
        self.seen_text = text
        return [IdentifiedMedicine(line, line, None, None) for line in text.splitlines()]


def two(first: str | Exception, second: str | Exception) -> tuple[Asked, Asked]:
    return Asked("first", first), Asked("second", second)


async def read_by_two(
    pair: tuple[Asked, Asked], kind: ScanKind, alone: Asked | None = None
) -> dict[str, bool]:
    """Each line found, with whether only one reader read it."""
    scan = ExtractThenIdentify(
        alone or Asked("alone", RuntimeError("not asked")), EachLine(), Finder(), pair=pair
    )
    return {line.raw_text: line.read_once for line in await scan.read(b"IMG", "image/png", kind)}


async def test_a_shelf_gives_the_names_of_both_readers_and_marks_what_only_one_read() -> None:
    pair = two("Risek 40\nLibrax\nRISKONO", "Risek 40\nLibrax\nROTEC")

    found = await read_by_two(pair, ScanKind.SHELF)

    assert found == {"Risek 40": False, "Librax": False, "RISKONO": True, "ROTEC": True}


async def test_a_box_both_readers_wrote_is_one_line_with_the_fuller_text() -> None:
    pair = two("OMESAR 10 mg\nOMESAR 20 mg", "Omesar 10 mg film-coated tablets\nOmesar 20 mg")
    scan = ExtractThenIdentify(Asked("alone", ""), EachLine(), Finder(), pair=pair)

    lines = await scan.read(b"IMG", "image/png", ScanKind.SHELF)

    assert lines == [
        ExtractedLine("Omesar 10 mg film-coated tablets", "Omesar", "10 mg", "film-coated tablets"),
        ExtractedLine("OMESAR 20 mg", "OMESAR", "20 mg", None),
    ]


async def test_a_trademark_is_no_part_of_a_name_however_it_was_written() -> None:
    # The box of Penetro (2026-12-24): the sign stands alone beside the Arabic name, one reader
    # wrote its letters, and "TM بينترو" matched the registered name only at 0.7
    identifier = Identifier([IdentifiedMedicine("بينترو", "بينترو", "20 mg", None)])
    scan = ExtractThenIdentify(Reader("TM بينترو\n20 mg"), identifier, Finder())

    (line,) = await scan.read(b"IMG", "image/png", ScanKind.BOX)

    assert identifier.seen_text.strip() == "بينترو\n20 mg"
    assert line == ExtractedLine("بينترو", "بينترو", "20 mg", None)

    pair = two("Panadol® Extra\nAcretin™ 0.025%\nATMO", "PANADOL (TM) EXTRA\nACRETIN 0.025%\nATMO")
    assert await read_by_two(pair, ScanKind.SHELF) == {
        "Panadol Extra": False,
        "Acretin 0.025%": False,
        "ATMO": False,  # these letters inside a name are the name
    }


async def test_the_list_of_a_shelf_is_taken_as_it_was_read_and_no_model_goes_over_it() -> None:
    # The model dropped 8 of 20 names of one shelf and renamed the other 12. The reader answers a
    # shelf with names only, so there is nothing left to pick out.
    class NeverAsked:
        async def identify(
            self, text: str, kind: ScanKind, search: CandidateFinder
        ) -> list[IdentifiedMedicine]:
            raise AssertionError("asked about a shelf")

    text = "Musidin\n312.5mg/5ml\nLodopin-V 5mg/60 mg Tablets"  # a strength alone names nothing
    finder = Finder()
    for pair in (None, two(text, text)):
        scan = ExtractThenIdentify(Reader(text), NeverAsked(), finder, pair=pair)

        assert await scan.read(b"IMG", "image/png", ScanKind.SHELF) == [
            ExtractedLine("Musidin", "Musidin", None, None),
            ExtractedLine("Lodopin-V 5mg/60 mg Tablets", "Lodopin-V", "5mg/60 mg", "Tablets"),
        ]
    assert finder.queries == []


async def test_a_strength_only_one_reader_read_leaves_the_line_unsure() -> None:
    pair = two("Lapravis\nLevitra 10 mg", "LAPRAVIS 50mg\nLevitra 20 mg")

    found = await read_by_two(pair, ScanKind.SHELF)

    assert found == {
        "Levitra 10 mg": True,
        "LAPRAVIS 50mg": True,  # both read the name, nobody else read a 50
        "Levitra 20 mg": True,
    }


async def test_a_prescription_takes_its_names_from_the_first_reader_only() -> None:
    # real readings of one handwritten "Mobitil 15 mg": the second named another real medicine
    pair = two("Mobilel 15 mg\nBrufen 400", "Motilium 15 mg\nBrufen 400")

    found = await read_by_two(pair, ScanKind.PRESCRIPTION)

    assert found == {"Mobilel 15 mg": True, "Brufen 400": False}


@pytest.mark.parametrize("kind", [ScanKind.PRESCRIPTION, ScanKind.SHELF])
@pytest.mark.parametrize("failed", [0, 1])
async def test_when_one_reader_fails_the_other_answers_and_nothing_is_sure(
    kind: ScanKind, failed: int
) -> None:
    answers: list[str | Exception] = ["Panadol Extra", "Panadol Extra"]
    answers[failed] = TimeoutError("slow")

    assert await read_by_two(two(*answers), kind) == {"Panadol Extra": True}


async def test_when_the_first_reader_sees_no_text_the_second_one_is_used() -> None:
    assert await read_by_two(two("", "Panadol Extra"), ScanKind.PRESCRIPTION) == {
        "Panadol Extra": True
    }


async def test_when_both_readers_fail_the_scan_fails() -> None:
    pair = two(TimeoutError("first is slow"), RuntimeError("second is down"))

    with pytest.raises(TimeoutError, match="first is slow"):
        await read_by_two(pair, ScanKind.SHELF)


async def test_a_box_is_read_by_one_reader_alone_and_never_marked() -> None:
    pair, alone = two("a", "b"), Asked("alone", "Panadol Extra")

    assert await read_by_two(pair, ScanKind.BOX, alone) == {"Panadol Extra": False}
    assert (pair[0].kinds, pair[1].kinds) == ([], [])


async def test_both_readers_are_asked_at_the_same_time() -> None:
    import asyncio

    started = asyncio.Event()

    class Waits(Asked):
        async def read_text(self, image: bytes, media_type: str, kind: ScanKind) -> str:
            await asyncio.wait_for(started.wait(), 1)  # only the other reader sets it
            return "Panadol Extra"

    class Starts(Asked):
        async def read_text(self, image: bytes, media_type: str, kind: ScanKind) -> str:
            started.set()
            return "Panadol Extra"

    found = await read_by_two((Waits("a", ""), Starts("b", "")), ScanKind.SHELF)

    assert found == {"Panadol Extra": False}


async def test_a_name_is_sure_only_when_both_readers_wrote_that_very_name() -> None:
    class Corrects:
        async def identify(
            self, text: str, kind: ScanKind, search: CandidateFinder
        ) -> list[IdentifiedMedicine]:
            await search.find("Augmentin", 5)
            return [IdentifiedMedicine(text.splitlines()[0], "AUGMENTIN", None, None)]

    async def read(first: str, second: str) -> tuple[str, bool]:
        scan = ExtractThenIdentify(
            Asked("alone", ""), Corrects(), Finder(), pair=two(first, second)
        )
        (line,) = await scan.read(b"IMG", "image/png", ScanKind.PRESCRIPTION)
        return line.name, line.read_once

    assert await read("Augmentin tab", "1. Augmentin tablets") == ("AUGMENTIN", False)
    assert await read("Augmentn tab", "1. Augmentin tablets") == ("Augmentn tab", True)
