"""Embedding stored chunks and retrieving cited passages (hybrid: vectors + text), with fakes."""

import asyncio
import time
from collections.abc import Sequence

from pharmavique.knowledge.application.embed_chunks import EmbedChunks
from pharmavique.knowledge.application.retrieve import RetrievePassages
from pharmavique.knowledge.domain.retrieval import Passage, fuse


class FakeEmbedder:
    model = "fake-embed"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[float(len(t)), 1.0] for t in texts]


class FakeVectors:
    def __init__(self, missing: list[tuple[str, str]]) -> None:
        self.pending = list(missing)
        self.saved: dict[str, list[float]] = {}

    async def missing(self, model: str, limit: int) -> list[tuple[str, str]]:
        return [p for p in self.pending if p[0] not in self.saved][:limit]

    async def save(self, model: str, vectors: Sequence[tuple[str, list[float]]]) -> None:
        self.saved.update(dict(vectors))


def passage(chunk_id: str, text: str = "") -> Passage:
    return Passage(
        chunk_id=chunk_id,
        list_name="dhpc",
        title=f"title {chunk_id}",
        text=text or f"text of {chunk_id}",  # distinct texts: equal texts take one place
        source_ref=f"https://www.sfda.gov.sa/{chunk_id}",
        published="2026-10-01",
        register_numbers=("1-1",),
        ocr=False,
    )


class FakeSearch:
    def __init__(self, by_vector: list[Passage], by_text: list[Passage]) -> None:
        self.vector_hits = by_vector
        self.text_hits = by_text
        self.filters: list[tuple[str, ...]] = []
        self.names: list[str] = []

    async def by_vector(
        self,
        model: str,
        vector: list[float],
        register_numbers: Sequence[str],
        limit: int,
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        self.filters.append(tuple(register_numbers))
        return self.vector_hits[:limit]

    async def by_text(
        self, query: str, register_numbers: Sequence[str], limit: int, lists: Sequence[str] = ()
    ) -> list[Passage]:
        return self.text_hits[:limit]

    async def by_name(self, name: str, limit: int) -> list[Passage]:
        self.names.append(name)
        return self.text_hits[:limit]


async def test_only_chunks_without_a_vector_for_the_model_are_embedded_in_batches() -> None:
    vectors = FakeVectors([("a", "one"), ("b", "two"), ("c", "three")])
    embedder = FakeEmbedder()

    report = await EmbedChunks(vectors, embedder, batch_size=2).run()

    assert report.embedded == 3
    assert embedder.calls == [["one", "two"], ["three"]]
    assert vectors.saved["c"] == [5.0, 1.0]


async def test_an_embedding_failure_stops_and_reports_what_was_done() -> None:
    class Failing(FakeEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            if len(self.calls) == 1:
                raise RuntimeError("HTTP 504")
            return await super().embed(texts)

    vectors = FakeVectors([("a", "one"), ("b", "two")])

    report = await EmbedChunks(vectors, Failing(), batch_size=1).run()

    assert report.embedded == 1
    assert report.stopped_by == "HTTP 504"


async def test_passages_found_by_both_signals_rank_first() -> None:
    search = FakeSearch(
        by_vector=[passage("v1"), passage("both")], by_text=[passage("both"), passage("t1")]
    )

    found = await RetrievePassages(search, FakeEmbedder()).search("warning", limit=3)

    assert [p.chunk_id for p in found] == ["both", "v1", "t1"]


async def test_retrieval_works_on_text_alone_when_no_embedder_is_configured() -> None:
    search = FakeSearch(by_vector=[], by_text=[passage("t1")])

    found = await RetrievePassages(search, None).search("warning", limit=3)

    assert [p.chunk_id for p in found] == ["t1"]


async def test_a_failing_embedder_falls_back_to_text_search() -> None:
    class Down(FakeEmbedder):
        async def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise RuntimeError("down")

    search = FakeSearch(by_vector=[passage("v1")], by_text=[passage("t1")])

    found = await RetrievePassages(search, Down()).search("warning", limit=3)

    assert [p.chunk_id for p in found] == ["t1"]


async def test_passages_can_be_limited_to_a_product() -> None:
    search = FakeSearch(by_vector=[passage("v1")], by_text=[])

    await RetrievePassages(search, FakeEmbedder()).search("x", register_numbers=["1-1"], limit=2)

    assert search.filters == [("1-1",)]


class PerTextSearch(FakeSearch):
    """Vector hits chosen by which text was embedded (FakeEmbedder puts its length first)."""

    def __init__(self, by_length: dict[int, list[Passage]], by_text: list[Passage]) -> None:
        super().__init__([], by_text)
        self.by_length = by_length
        self.text_queries: list[str] = []

    async def by_vector(
        self,
        model: str,
        vector: list[float],
        register_numbers: Sequence[str],
        limit: int,
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        return self.by_length.get(int(vector[0]), [])[:limit]

    async def by_text(
        self, query: str, register_numbers: Sequence[str], limit: int, lists: Sequence[str] = ()
    ) -> list[Passage]:
        self.text_queries.append(query)
        return self.text_hits[:limit]


async def test_the_users_own_words_and_the_english_query_are_both_searched() -> None:
    # evaluation 2026-12-03, root cause C: the documents are English, so an Arabic question
    # found the right passage 62% of the time; the model writes an English query, and the
    # user's own words still count
    query, question = "infusion reaction premedication", "ماذا أفعل عند رد فعل الحقن؟"
    search = PerTextSearch(
        {len(query): [passage("from-query")], len(question): [passage("from-question")]},
        by_text=[passage("from-text")],
    )
    embedder = FakeEmbedder()

    found = await RetrievePassages(search, embedder).search(query, limit=3, question=question)

    assert {p.chunk_id for p in found} == {"from-query", "from-question", "from-text"}
    assert embedder.calls == [[query, question]]
    assert search.text_queries == [query]


async def test_a_question_that_is_the_query_is_not_searched_twice() -> None:
    embedder = FakeEmbedder()

    await RetrievePassages(FakeSearch([], []), embedder).search("warning", question=" warning ")

    assert embedder.calls == [["warning"]]


async def test_the_word_search_counts_as_much_as_the_search_by_meaning() -> None:
    # measured 2026-12-06: once rare words weigh more, the word search alone found the answer
    # for 93% of English questions; at half weight it was held below weaker vector matches
    search = FakeSearch(
        by_vector=[passage("other"), passage("meaning")], by_text=[passage("words")]
    )

    found = await RetrievePassages(search, FakeEmbedder()).search("warning", limit=3)

    assert [p.chunk_id for p in found] == ["other", "words", "meaning"]


def test_a_ranking_with_less_weight_counts_less() -> None:
    heavy, light = [passage("a"), passage("b")], [passage("b"), passage("a")]

    assert [p.chunk_id for p in fuse(heavy, light, limit=2, weights=(1.0, 0.5))] == ["a", "b"]


async def test_a_name_is_looked_up_as_written_in_the_passages_not_by_meaning() -> None:
    # evaluation 2026-12-03, root cause C: a brand not registered here is named in its US label;
    # a search by meaning of a bare brand name finds whatever reads alike
    search = FakeSearch(by_vector=[passage("alike")], by_text=[passage("names-it")])
    embedder = FakeEmbedder()

    found = await RetrievePassages(search, embedder).named(" AZILECT ", limit=3)

    assert [p.chunk_id for p in found] == ["names-it"]
    assert search.names == ["AZILECT"]
    assert embedder.calls == []


class FakeReranker:
    def __init__(self, scores: dict[str, float] | None = None) -> None:
        self.by_text = scores or {}
        self.calls: list[tuple[str, list[str]]] = []

    async def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        self.calls.append((query, list(texts)))
        if not self.by_text:
            raise ConnectionError("daily allowance used up")
        return [self.by_text.get(text.split("\n", 1)[1], 0.0) for text in texts]


async def test_a_reranker_orders_the_candidates_by_how_well_each_answers_the_query() -> None:
    # evaluation 2026-12-06: the answer was among the first 20 far more often than in the 4 the
    # assistant reads; a reranker that reads each passage with the query put it there for 95%
    search = FakeSearch(
        by_vector=[passage("near", "near"), passage("answer", "answer")], by_text=[]
    )
    reranker = FakeReranker({"near": 0.1, "answer": 0.9})

    found = await RetrievePassages(search, FakeEmbedder(), reranker).search(
        "fentanyl benzodiazepines", limit=2, question="وش خطر الفنتانيل مع المنومات؟"
    )

    assert [p.chunk_id for p in found] == ["answer", "near"]
    query, texts = reranker.calls[0]
    assert query == "fentanyl benzodiazepines"  # the English words: the reranker reads English
    assert texts == ["title near\nnear", "title answer\nanswer"]


async def test_without_the_reranker_the_passages_keep_the_search_order() -> None:
    search = FakeSearch(
        by_vector=[passage("near", "near"), passage("answer", "answer")], by_text=[]
    )

    found = await RetrievePassages(search, FakeEmbedder(), FakeReranker()).search("q", limit=2)

    assert [p.chunk_id for p in found] == ["near", "answer"]


class SlowSearch(FakeSearch):
    async def by_vector(
        self,
        model: str,
        vector: list[float],
        register_numbers: Sequence[str],
        limit: int,
        lists: Sequence[str] = (),
    ) -> list[Passage]:
        await asyncio.sleep(0.2)
        return await super().by_vector(model, vector, register_numbers, limit)

    async def by_text(
        self, query: str, register_numbers: Sequence[str], limit: int, lists: Sequence[str] = ()
    ) -> list[Passage]:
        await asyncio.sleep(0.2)
        return await super().by_text(query, register_numbers, limit)


async def test_the_three_searches_run_together() -> None:
    # assistant speed plan D18: the query's and the question's searches by meaning and the word
    # search were one after another (three round trips)
    search = SlowSearch([], [])
    retrieve = RetrievePassages(search, FakeEmbedder())

    started = time.perf_counter()
    await retrieve.search("warfarin bleeding", question="هل الوارفارين يسبب نزيف؟")

    assert time.perf_counter() - started < 0.45  # one round (0.2 s), not three (0.6 s)
