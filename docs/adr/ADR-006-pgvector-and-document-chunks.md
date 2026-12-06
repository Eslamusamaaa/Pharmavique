# ADR-006: Vector store in Postgres (pgvector) and chunks of official documents

| | |
|---|---|
| Status | **Accepted** (owner, 2026-11-18) |
| Date | 2026-11-18 |
| Related | ADR-003 (search), ADR-004 (scalability), ADR-005 (providers), [PHASE_2_PLAN.md](../PHASE_2_PLAN.md) |

## Context

The assistant must answer from retrieved official text with citations. What we hold today (lists-1,
2026-11-18): about 2.05 million characters of document text (94 DHPC letters, 270 safety-alert
documents, 54 of them read by OCR), plus short records (146 recalls with detail pages, 578 risk
minimization rows, 241 safety-labeling updates). The catalog has about 9,000 products. pgvector 0.8.7
is already installed in our Postgres 17.

## Decision

- **No separate vector database.** Chunks and their vectors live in a `knowledge` schema in the same
  Postgres, one row per chunk with an `embedding vector(N)` column (N from the embedding model,
  1024 for BGE-M3) and an HNSW index added when vectors exist. The store is a port, so it can move.
- **The `knowledge` context is un-parked** for official SFDA documents (not for leaflets, which we do
  not have). It owns chunks, their provenance and the retrieval over them.
- **A chunk always keeps its provenance**: list, row key, source URL or file, fetch time, snapshot,
  trust level, whether the text came from OCR, and the linked product register numbers from the
  catalog's list links. Every answer cites a chunk; a chunk cites its document.
- **Chunking is deterministic code** in the domain: paragraphs are kept whole where possible, chunks
  are about 1,200 characters with about 200 characters of overlap, and a chunk never mixes two
  documents. Short records (a recall, an RMM row, a labeling update) are one chunk each. Rebuilding
  gives the same chunk ids for the same text (content hash), so re-embedding only touches changes.
- **Retrieval is hybrid** like product search: trigram and full-text signals plus the vector signal,
  fused with RRF (ADR-003). The vector part is switched on when the embedding adapter has a key.
- The embedding model is set by configuration; a model change means a re-embed job, never mixing
  vectors from two models (the row records `embedding_model`).

## Consequences

- One database to run, back up and secure; joins inside the `knowledge` schema only.
- At our size an HNSW index on a few thousand vectors is small; ADR-004 still applies if it grows.
- OCR chunks are marked so the assistant can say the quoted text was read from a scan.

## Update 2026-12-03: the HNSW index

The index was described above but never built: every question compared the query with all 36,000
vectors, 19 seconds measured on Neon. Migration `knowledge_0002` builds
`ix_chunk_embedding_hnsw` (`vector_cosine_ops`, the `<=>` the retrieval orders by), single-process
with 256 MB of working memory, since Docker caps the shared memory a parallel build needs at 64 MB.
Locally the vector query went from 319 ms to 5 ms.

The retrieval filters by model and register numbers, and pgvector applies those filters after the
index scan, so a plain scan can return fewer rows than asked, or none. The query therefore runs with
`SET LOCAL hnsw.iterative_scan = strict_order` (pgvector 0.8, on both Docker and Neon), which keeps
scanning until enough rows pass the filters. A test makes the wanted rows the farthest from the
query and checks they are still found.


## Update 2026-12-06: half-precision vectors and the search words in their own table

Neon's free plan holds 1,024 MB, and a migration failed with 150 MB free (docs/DEPLOY_VERCEL_NEON.md,
"Room on Neon"). The vectors are now `halfvec(1024)`, indexed with `halfvec_cosine_ops`
(`knowledge_0006`, `knowledge_0007`). The HNSW index went from 281 MB to 93 MB and the `knowledge`
schema from 699 MB to 360 MB (local database, 35,955 chunks). The unused trigram index on the chunk
text is gone (`knowledge_0003`). The full-text words live in `knowledge.chunk_search`, one row per
chunk, kept in step by triggers on insert and on a change of title or text (`knowledge_0004`).
Adding them as a stored column would have rewritten the chunk table and all its indexes.

An index on the words worked out at query time was tried first. It needs no table, but ranking a
common word ("patient", in 24,000 chunks) took 6.5 s, so the words are stored.

Retrieval on the same golden questions (`retrieval-20261206-1310-after-room`, against
`retrieval-20261206-0914-mix-lists`): what the assistant reads kept MRR 0.84 in English and Arabic.
English hit@6 went from 95% to 94% (one question of 149). The search by meaning alone went from
87% to 89% hit@6 in English and from 73% to 74% in Arabic. The word search ranks tied scores by
chunk id, so it returns the same passages each time.
