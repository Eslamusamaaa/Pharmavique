"""Learning from corrections: what is kept, from whom, and what the next scan does with it."""

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from pharmavique.recognition.application.corrections import CorrectionService
from pharmavique.recognition.application.scan import ScanImage
from pharmavique.recognition.domain.corrections import (
    MAX_LETTERS,
    PEOPLE_NEEDED,
    Correction,
    correction,
    offered,
)
from pharmavique.recognition.domain.scans import (
    ExtractedLine,
    LineConfidence,
    MatchCandidate,
    ScanKind,
)

ME = uuid4()


@pytest.mark.parametrize(
    ("read", "chosen", "word", "brand"),
    [
        ("Glucofage 500", "GLUCOPHAGE 500 MG TAB", "glucofage", "glucophage"),
        ("Panadel Extra", "PANADOL EXTRA TAB", "panadelextra", "panadol extra"),
        ("Nexuim", "NEXIUM 40 MG TABLET", "nexuim", "nexium"),
    ],
)
def test_a_misread_name_is_kept_with_the_brand_only(
    read: str, chosen: str, word: str, brand: str
) -> None:
    assert correction(read, chosen, None) == Correction(word, brand)


def test_the_arabic_name_counts_too() -> None:
    found = correction("بنادوك", "PANADOL TAB", "بنادول اقراص")
    assert found is not None
    assert found.brand == "بنادول"


@pytest.mark.parametrize(
    ("read", "chosen"),
    [
        ("Panadol", "PANADOL EXTRA TAB"),  # a part of the name: nothing was misread
        ("Panadol Extra", "PANADOL TAB"),
        ("Ahmed Hassan", "AMOXIL 500 MG CAPSULE"),  # a person's name
        ("Mohamed Ali", "MOTILIUM 10 MG TAB"),
        ("Zyx", "ZYXA"),  # too short to say anything
        ("500 mg", "PANADOL TAB"),
        ("a" * (MAX_LETTERS + 1), "a" * MAX_LETTERS + "b"),
    ],
)
def test_anything_else_is_not_kept(read: str, chosen: str) -> None:
    assert correction(read, chosen, None) is None


def test_others_are_offered_a_brand_only_when_enough_people_chose_it() -> None:
    assert offered(None, {"glucophage": PEOPLE_NEEDED - 1}) == ()
    assert offered(None, {"glucophage": PEOPLE_NEEDED}) == ("glucophage",)
    assert offered("glucophage", {}) == ("glucophage",)  # my own helps me at once
    assert offered("b", {"a": 9, "b": 3}) == ("b", "a")


class Store:
    def __init__(self) -> None:
        self.answers: dict[UUID, bool] = {}
        self.rows: dict[tuple[str, UUID], str] = {}

    async def agreed(self, user_id: UUID) -> bool | None:
        return self.answers.get(user_id)

    async def answer(self, user_id: UUID, agreed: bool, at: datetime) -> None:
        self.answers[user_id] = agreed
        if not agreed:
            self.rows = {k: v for k, v in self.rows.items() if k[1] != user_id}

    async def keep(self, user_id: UUID, found: Correction, at: datetime) -> bool:
        if not self.answers.get(user_id):
            return False
        self.rows[found.word, user_id] = found.brand
        return True

    async def mine(self, user_id: UUID, words: Collection[str]) -> Mapping[str, str]:
        return {w: b for (w, u), b in self.rows.items() if u == user_id and w in words}

    async def people(self, words: Collection[str]) -> Mapping[str, Mapping[str, int]]:
        found: dict[str, Counter[str]] = defaultdict(Counter)
        for (word, _), brand in self.rows.items():
            if word in words:
                found[word][brand] += 1
        return found

    async def forget(self, user_id: UUID) -> None:
        await self.answer(user_id, False, datetime.now(UTC))
        self.answers.pop(user_id)


class BrokenStore(Store):
    async def people(self, words: Collection[str]) -> Mapping[str, Mapping[str, int]]:
        raise ConnectionError


class Clock:
    def now(self) -> datetime:
        return datetime(2026, 12, 24, tzinfo=UTC)


class Reader:
    def __init__(self, name: str) -> None:
        self.line = ExtractedLine(name, name, "500 mg", None)

    async def read(self, image: bytes, media_type: str, kind: ScanKind) -> list[ExtractedLine]:
        return [self.line]


class Finder:
    """Near names for a misread one, the brand's own products for a well read one."""

    def __init__(self, first_score: float = 0.6) -> None:
        self.first_score = first_score
        self.queries: list[str] = []

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        self.queries.append(query)
        if query.startswith("glucophage"):
            return [
                MatchCandidate("G500", None, "GLUCOPHAGE 500 MG TAB", 0.95),
                MatchCandidate("X", None, "GLUCOPHAGE XR 500 MG TAB", 0.9),
            ]
        return [MatchCandidate("F1", None, "GLUCOFAST 500 MG TAB", self.first_score)]


async def scan(
    store: Store, finder: Finder, user: UUID | None = ME, name: str = "Glucofage"
) -> tuple[LineConfidence, bool, list[tuple[str, bool]]]:
    service = CorrectionService(store, Clock())
    scanner = ScanImage(Reader(name), finder, corrections=service)
    result = await scanner.run(b"photo", "image/png", ScanKind.PRESCRIPTION, user)
    (line,) = result.lines
    candidates = [(c.register_number, c.from_people) for c in line.candidates]
    return line.confidence, line.one_match, candidates


async def learnt(store: Store, *users: UUID) -> None:
    service = CorrectionService(store, Clock())
    for user in users:
        await service.answer(user, True)
        assert await service.learn(user, "Glucofage 500", "GLUCOPHAGE 500 MG TAB", None)


async def test_nothing_is_kept_before_the_person_agrees_and_a_no_deletes_it() -> None:
    store = Store()
    service = CorrectionService(store, Clock())

    assert await service.learn(ME, "Glucofage", "GLUCOPHAGE 500 MG TAB") is False
    await learnt(store, ME)
    assert store.rows
    await service.answer(ME, False)
    assert store.rows == {}


async def test_my_correction_is_offered_to_me_first_and_the_line_stays_unsure() -> None:
    store, finder = Store(), Finder()
    await learnt(store, ME)

    confidence, one, candidates = await scan(store, finder)

    assert candidates == [("G500", True), ("F1", False)]  # only the brand chosen, not its XR
    assert (confidence, one) == (LineConfidence.UNCERTAIN, False)
    assert finder.queries[-1] == "glucophage 500 mg"  # with the strength read on this photo


async def test_others_see_it_only_after_three_people() -> None:
    store = Store()
    await learnt(store, uuid4(), uuid4())
    assert (await scan(store, Finder()))[2] == [("F1", False)]
    assert (await scan(store, Finder(), user=None))[2] == [("F1", False)]

    await learnt(store, uuid4())
    assert (await scan(store, Finder()))[2][0] == ("G500", True)


async def test_a_sure_name_keeps_its_place_and_the_person_then_chooses() -> None:
    # "Glucofast" may be read well, or be a misread Glucophage as it was for three people
    store, sure = Store(), Finder(first_score=0.95)
    assert (await scan(store, sure))[:2] == (LineConfidence.CONFIDENT, True)

    await learnt(store, ME)
    assert await scan(store, sure) == (
        LineConfidence.CONFIDENT,
        False,
        [("F1", False), ("G500", True)],
    )


async def test_a_scan_answers_when_the_corrections_cannot_be_read() -> None:
    assert (await scan(BrokenStore(), Finder()))[2] == [("F1", False)]


async def test_a_correction_does_not_reorder_the_products_that_were_found_anyway() -> None:
    class Both(Finder):
        async def find(self, query: str, limit: int) -> list[MatchCandidate]:
            tablet = MatchCandidate("TAB", None, "GLUCOPHAGE 500 MG TAB", 0.6)
            vial = MatchCandidate("VIAL", None, "GLUCOPHAGE 500 MG VIAL", 0.6)
            other = MatchCandidate("F1", None, "GLUCOFAST 500 MG TAB", 0.6)
            return [vial, tablet] if query.startswith("glucophage") else [other, tablet]

    store = Store()
    await learnt(store, ME)

    assert (await scan(store, Both()))[2] == [("TAB", True), ("VIAL", True), ("F1", False)]
