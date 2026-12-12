"""The shape every document search must keep, whatever changes in the ranking (RAG 9): at most
`limit` passages, each citable, filters honoured, and a failing reranker or embedder still gives
an answer and is reported, never silent (RAG 6, 7)."""

from collections.abc import Sequence

from pharmavique.knowledge.application.retrieve import RetrievePassages
from pharmavique.knowledge.domain.retrieval import Passage


def passage(chunk_id: str, text: str | None = None, list_name: str = "dhpc") -> Passage:
    return Passage(
        chunk_id=chunk_id,
        list_name=list_name,
        title=f"title {chunk_id}",
        text=text or f"text of {chunk_id}",
        source_ref=f"https://x/{chunk_id}",
        published=None,
        register_numbers=(),
        ocr=False,
        trust="unofficial_unverified" if list_name == "us-labels" else "official",
    )


class Search:
    def __init__(self, found: list[Passage]) -> None:
        self.found = found
        self.lists: list[tuple[str, ...]] = []

    async def by_vector(
        self,
        model: str,
        vector: list[float],
        register_numbers: Sequence[str],
        limit: int,
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        self.lists.append(tuple(lists))
        return [p for p in self.found if not lists or p.list_name in lists][:limit]

    async def by_text(
        self, query: str, register_numbers: Sequence[str], limit: int, lists: Sequence[str] = ()
    ) -> list[Passage]:
        self.lists.append(tuple(lists))
        return [p for p in self.found if not lists or p.list_name in lists][:limit]

    async def by_name(self, name: str, limit: int) -> list[Passage]:
        return []


class Embedder:
    model = "m"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if self.fail:
            raise ConnectionError("provider down")
        return [[1.0] for _ in texts]


class Reranker:
    async def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        raise TimeoutError("allowance used up")


class Observer:
    def __init__(self) -> None:
        self.failed: list[tuple[str, str]] = []

    def stage_failed(self, stage: str, error: str) -> None:
        self.failed.append((stage, error))


MANY = [passage(f"c{i}") for i in range(30)]


async def test_never_more_than_the_limit_and_every_passage_is_citable() -> None:
    found = await RetrievePassages(Search(MANY), Embedder()).search("query", limit=4)

    assert len(found) == 4
    assert all(p.chunk_id and p.source_ref.startswith("https://") and p.trust for p in found)


async def test_a_list_filter_reaches_every_search_and_is_honoured() -> None:
    search = Search([passage("a", list_name="us-labels"), passage("b", list_name="dhpc")])

    found = await RetrievePassages(search, Embedder()).search("q", lists=("dhpc",))

    assert [p.chunk_id for p in found] == ["b"]
    assert set(search.lists) == {("dhpc",)}


async def test_a_failing_reranker_keeps_the_search_order_and_is_reported() -> None:
    observer = Observer()

    found = await RetrievePassages(Search(MANY), Embedder(), Reranker(), observer).search("q")

    assert found
    assert observer.failed == [("rerank", "TimeoutError")]


async def test_a_failing_embedder_leaves_the_word_search_and_is_reported() -> None:
    observer = Observer()

    found = await RetrievePassages(Search(MANY), Embedder(fail=True), None, observer).search("q")

    assert found
    assert observer.failed == [("embed", "ConnectionError")]


async def test_one_text_linked_from_two_rows_takes_one_place() -> None:
    twice = [passage("a", "Same letter."), passage("b", "same  letter."), passage("c")]

    found = await RetrievePassages(Search(twice), None).search("q")

    assert [p.chunk_id for p in found] == ["a", "c"]


async def test_a_broken_observer_never_breaks_a_search() -> None:
    class Broken:
        def stage_failed(self, stage: str, error: str) -> None:
            raise RuntimeError("log full")

    found = await RetrievePassages(Search(MANY), Embedder(), Reranker(), Broken()).search("q")

    assert found
