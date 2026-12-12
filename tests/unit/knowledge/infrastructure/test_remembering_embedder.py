"""Query vectors are remembered in the process: a repeated search asks the provider once (RAG 3)."""

from collections.abc import Sequence

from pharmavique.knowledge.infrastructure.openai_embedder import RememberingEmbedder


class Counting:
    model = "bge-m3"

    def __init__(self) -> None:
        self.asked: list[list[str]] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.asked.append(list(texts))
        return [[float(len(t))] for t in texts]


async def test_the_same_text_is_embedded_once() -> None:
    inner = Counting()
    embedder = RememberingEmbedder(inner)

    first = await embedder.embed(["liver warning", "سؤال"])
    second = await embedder.embed(["سؤال", "new words"])

    assert inner.asked == [["liver warning", "سؤال"], ["new words"]]
    assert second[0] == first[1]
    assert embedder.model == "bge-m3"


async def test_only_the_most_recent_texts_are_kept() -> None:
    inner = Counting()
    embedder = RememberingEmbedder(inner, size=2)

    await embedder.embed(["a"])
    await embedder.embed(["b"])
    await embedder.embed(["c"])
    await embedder.embed(["a"])

    assert inner.asked == [["a"], ["b"], ["c"], ["a"]]
