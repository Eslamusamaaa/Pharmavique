"""Use case: rebuild the knowledge chunks of one official list. Safe to repeat."""

from dataclasses import dataclass, replace

from pharmavique.knowledge.application.ports import ChunkStore, DocumentSource, RowProducts
from pharmavique.knowledge.domain.chunks import Chunk, chunk_document

# A full rebuild may not leave a list with less than this share of the chunks it has: a wrong run
# id or a crawl that read nothing would otherwise delete the list (RAG 15).
MIN_KEPT_SHARE = 0.6


class ShrinkRefused(RuntimeError):
    """A full rebuild would remove most of a list; run it again with `force` if that is meant."""


@dataclass(frozen=True, slots=True)
class ChunkReport:
    list_name: str
    documents: int
    empty: int
    chunks: int
    ocr_chunks: int
    # the rows whose document gave no text, so no chunk: they are never offered again (RAG 14)
    empty_rows: tuple[tuple[str, str], ...] = ()  # (row key, title)


class BuildChunks:
    def __init__(
        self, source: DocumentSource, store: ChunkStore, products: RowProducts | None = None
    ) -> None:
        self._source = source
        self._store = store
        self._products = products

    async def run(self, list_name: str, *, force: bool = False) -> ChunkReport:
        """Make the stored chunks of the list exactly those of the source (a full rebuild).
        Refused when it would keep less than `MIN_KEPT_SHARE` of the stored chunks, unless
        `force`."""
        chunks, report = await self._cut(list_name)
        if not force:
            stored = await self._store.count(list_name)
            if stored and len(chunks) < stored * MIN_KEPT_SHARE:
                raise ShrinkRefused(
                    f"{list_name}: the rebuild has {len(chunks)} chunks where {stored} are stored"
                )
        await self._store.replace(list_name, chunks)
        return report

    async def run_additive(self, list_name: str) -> ChunkReport:
        """Add the source's chunks and keep everything already stored. For a source that holds only
        the new rows of a list: a full rebuild from it would erase the rest."""
        chunks, report = await self._cut(list_name)
        if chunks:
            await self._store.add(list_name, chunks)
        return report

    async def _cut(self, list_name: str) -> tuple[list[Chunk], ChunkReport]:
        documents = self._source.documents(list_name)
        by_row = await self._products.register_numbers(list_name) if self._products else {}
        chunks: list[Chunk] = []
        empty = 0
        empty_rows: list[tuple[str, str]] = []
        for document in documents:
            linked = by_row.get(document.row_key, ())
            if linked:
                numbers = sorted({*document.register_numbers, *linked})
                document = replace(document, register_numbers=tuple(numbers))
            found = chunk_document(document)
            if not found:
                empty += 1
                empty_rows.append((document.row_key, document.title))
            chunks.extend(found)
        return chunks, ChunkReport(
            list_name=list_name,
            documents=len(documents),
            empty=empty,
            chunks=len(chunks),
            ocr_chunks=sum(1 for chunk in chunks if chunk.ocr),
            empty_rows=tuple(empty_rows),
        )
