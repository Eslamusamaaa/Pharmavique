"""Document retrieval as a LangChain retriever (assistant speed plan D7, ADR-028).

A `BaseRetriever` over the existing hybrid search (`RetrievePassages`): vector search, word search,
fusion and reranking keep working on the same tables, with no new table and no re-embedding. The
application and domain layers stay free of LangChain; only this adapter knows it. Each passage
becomes a `Document` whose metadata carries everything needed to cite it.
"""

from collections.abc import Sequence
from typing import Any

from langchain_core.callbacks import (
    AsyncCallbackManagerForRetrieverRun,
    CallbackManagerForRetrieverRun,
)
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, SkipValidation

from pharmavique.knowledge.application.retrieve import RetrievePassages
from pharmavique.knowledge.domain.retrieval import Passage


def to_document(passage: Passage) -> Document:
    return Document(
        page_content=passage.text,
        metadata={
            "chunk_id": passage.chunk_id,
            "list": passage.list_name,
            "title": passage.title,
            "source_ref": passage.source_ref,
            "published": passage.published,
            "register_numbers": list(passage.register_numbers),
            "read_by_ocr": passage.ocr,
            "trust": passage.trust,
            "fetched_at": passage.fetched_at,
        },
    )


class PassageRetriever(BaseRetriever):
    """`ainvoke(query)` returns the passages for `query`. The search options of one call (the
    user's own words, a product, the lists, how many) are given with `with_options`, which returns
    a copy: one retriever is shared by every question."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    # a `RetrievePassages` (anything with its `search`): not validated by pydantic
    passages: SkipValidation[RetrievePassages]
    question: str = ""
    register_numbers: tuple[str, ...] = ()
    lists: tuple[str, ...] = ()
    limit: int = 6

    def with_options(
        self,
        *,
        question: str = "",
        register_numbers: Sequence[str] = (),
        lists: Sequence[str] = (),
        limit: int = 6,
    ) -> "PassageRetriever":
        return self.model_copy(
            update={
                "question": question,
                "register_numbers": tuple(register_numbers),
                "lists": tuple(lists),
                "limit": limit,
            }
        )

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> list[Document]:
        found = await self.passages.search(
            query, self.register_numbers, self.limit, question=self.question, lists=self.lists
        )
        return [to_document(passage) for passage in found]

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        raise NotImplementedError("the passage search is asynchronous: use ainvoke")


def document_record(document: Document) -> dict[str, Any]:
    """A retrieved document as the record the assistant's tool returns."""
    return {**document.metadata, "text": document.page_content}
