"""The document search as a LangChain retriever (speed plan D7): same passages, same options."""

from collections.abc import Sequence

from pharmavique.knowledge.domain.retrieval import Passage
from pharmavique.knowledge.infrastructure.langchain_retriever import (
    PassageRetriever,
    document_record,
)

FOUND = Passage(
    "c1",
    "us-labels",
    "RASAGILINE: warnings",
    "May cause sleepiness.",
    "https://dailymed.nlm.nih.gov/x",
    None,
    ("1-1",),
    False,
    trust="unofficial_unverified",
    fetched_at="2026-12-01T00:00:00+00:00",
)


class Passages:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[str, ...], int, str, tuple[str, ...]]] = []

    async def search(
        self,
        query: str,
        register_numbers: Sequence[str] = (),
        limit: int = 6,
        question: str = "",
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        self.calls.append((query, tuple(register_numbers), limit, question, tuple(lists)))
        return [FOUND]


async def test_the_retriever_passes_its_options_and_keeps_every_citation_field() -> None:
    passages = Passages()
    retriever = PassageRetriever(passages=passages)

    documents = await retriever.with_options(
        question="هل يسبب النعاس؟", register_numbers=["1-1"], lists=["us-labels"], limit=4
    ).ainvoke("rasagiline somnolence")

    assert passages.calls == [
        ("rasagiline somnolence", ("1-1",), 4, "هل يسبب النعاس؟", ("us-labels",))
    ]
    assert document_record(documents[0]) == {
        "chunk_id": "c1",
        "list": "us-labels",
        "title": "RASAGILINE: warnings",
        "source_ref": "https://dailymed.nlm.nih.gov/x",
        "published": None,
        "register_numbers": ["1-1"],
        "read_by_ocr": False,
        "trust": "unofficial_unverified",
        "fetched_at": "2026-12-01T00:00:00+00:00",
        "text": "May cause sleepiness.",
    }


async def test_options_of_one_question_never_stay_on_the_shared_retriever() -> None:
    passages = Passages()
    shared = PassageRetriever(passages=passages)

    await shared.with_options(question="first", lists=["dhpc"]).ainvoke("a")
    await shared.ainvoke("b")

    assert passages.calls[1] == ("b", (), 6, "", ())
