# Assistant speed plan

Status: decided by the owner on 2026-12-12, after the review "where the latency comes from"
(reviewed at commit `bc657b1`) and a question-by-question interview. Phase 1 done; phases 2, 3 and
4 and the chosen RAG fixes built on 2026-12-12 (see the last section); their evaluation runs are
still to be done, all at once, at the end (owner, 2026-12-12).

Decision record: `docs/adr/ADR-028-assistant-loop-and-retrieval.md`.

## Where the time goes (checked in the code on 2026-12-12)

Measured today: 28.8 s median for registry questions and 42.4 s for document questions in the
2026-12-07 evaluation runs (three attempts per question, free plans). The time is in the model
calls, not in our code (about 290 ms per question, tools 11 to 62 ms):

- a question may run the whole agent up to three times from scratch (`assistant/application/ask.py`,
  the `SOURCE_FIRST`/`USE_FIRST` and `CITE_FIRST` runs), every tool call repeated;
- every call carries a 10,131-character system prompt, 9 tool descriptions and up to 6 earlier turns;
- Groq's free plan allows 8,000 tokens a minute and one question uses 10,000 to 16,000, so later calls
  are refused and continue on a slower backup after waiting `FIRST_TIMEOUT` (25 s);
- the claim check is one more call on the same budget; in the evaluation it could not run on 61 of
  90 document answers.

Two claims of the review were corrected: the empty-answer and no-tool retries inside
`langgraph_agent.py` (NUDGE, VERIFY) already continue the same messages, only the three runs in
`ask.py` start from zero; and removing LangGraph alone would not remove `orjson`, which also arrives
through `langchain-core` → `langsmith` (`uv tree --invert --package orjson`).

## The owner's decisions

| # | Question | Decision |
|---|---|---|
| D1 | LangGraph | **Keep it, and move the two hand-written tool loops into it** (`recognition/infrastructure/llm_identifier.py`, `search/infrastructure/llm_resolver.py`): one way to run a tool loop in the project |
| D2 | LangChain | **Keep it** for talking to the models (5 providers, the Cloudflare patch) |
| D3 | `orjson` (Q-43) | If no fixed release by 2026-12-25, **extend the CI exception one month** and review again |
| D4 | The three from-zero runs in `ask.py` | **A review step inside the graph**: after the model, a step checks the answer; if it lacks a source or citations it adds the instruction and goes back to the model on the same messages. Guidance triage already knows goes into the first prompt |
| D5 | Claim check | **Keeps its current scope** (cited pages and documents, and drug-information, safety and interaction questions), but on a small model of its own and with **only the sources the answer cites** |
| D6 | A paid provider | **Measure after phases 1 and 2**, then the owner decides with real prices from the providers' sites |
| D7 | Document retrieval (RAG) | **Moves to LangChain as a retriever over our own tables**: no new tables, no re-embedding; vector search, text search, fusion and reranking keep working |
| D8 | Prompt guard | **Unchanged** (in front of the model, 10 s timeout) |
| D9 | While waiting | **Show the steps only** ("looking up Panadol", "reading the leaflet", "checking the answer"); the answer text appears only after every check |
| D10 | Tools per question | **All nine, always** |
| D11 | Earlier turns | **4 turns, 300 characters each** (was 6 and 600) |
| D12 | Repeated questions | **Cache the answer, with conditions**: only questions with no conversation history and no saved medicines; key is the normalized question, level and register number, never a user id; cleared when SFDA data refreshes |
| D13 | SFDA live site check | **The model keeps deciding** (unchanged) |
| D14 | Order | **In parallel with the pharmacy plan**: Nahdi batches run in the background meanwhile |
| D15 | Reasoning | First model: **low reasoning and an answer length cap** |
| D16 | Backup wait | `FIRST_TIMEOUT` **25 s → 8 s** |
| D17 | Small model | Conversation title, the spoken drug-name extractor and the claim check use **a small model with its own limit** |
| D18 | Small fixes | **All four**: one deadline from the API or the job down (the job stops at 90 s while the answer may take 150 + 60); run the per-product detail reads in `search_drugs` and the two vector searches together; shorten tool descriptions and the system prompt; move `SOURCE_FIRST`/`USE_FIRST`/`CITE_FIRST` out of the use case and drop the duplicate tool-error handling |

Because of D8, D10 and D13 the savings will be smaller than the review's estimate (2.5 to 6 s and 4
to 8 s): the prompt guard wait, the nine tool descriptions and the site check stay on the path.

## Phases

Every phase: a failing test first where behaviour changes, then the change; all five checks pass;
`facts-eval` and `rag-eval` re-run and compared with the 2026-12-07 runs (latency and answer quality,
recorded in `docs/PERFORMANCE.md`). A phase that makes answers worse is not shipped.

### Phase 1: settings and small fixes (D5, D15, D16, D17, D18)

- `bootstrap/ai.py`: a `profile` for `build_chat_model` (`answer`, `small`); the small profile for the
  title writer, the voice name extractor and the claim checker.
- First model: reasoning low and an output cap, using the parameter names Groq documents (Q-46).
- `fallback_model.py`: `FIRST_TIMEOUT` 8 s.
- Claim check: map each cited `[n]` back to the evidence it came from and send only those.
- One deadline passed down from the API or the job; the job never kills a run that is still allowed.
- `search_drugs` detail reads together; the two vector searches together.
- Prompt strings out of `ask.py`; shorter tool descriptions and prompt.

### Phase 2: LangGraph used as the one loop (D1, D4, D9, D11)

- A shared graph builder: model step, tools step, review step.
- The review step replaces the three from-zero runs in `ask.py` and the NUDGE and VERIFY turns.
- Guidance known from triage goes into the first prompt.
- The identifier and the resolver run on the same builder with their own prompts, tools and limits.
- Progress: the graph's steps are sent to the app as they happen (server-sent events); the final
  answer is sent once, after the guardrails. The mobile app and the web app show the steps (Q-47).
- Earlier turns: 4 at 300 characters (`assistant/domain/conversation.py`).

### Phase 3: retrieval as a LangChain retriever (D7)

- A LangChain retriever adapter that calls the existing hybrid search (`knowledge/application/retrieve.py`)
  over the existing tables; `knowledge/domain` and `knowledge/application` stay framework-free
  (import-linter contracts unchanged).
- `search_documents` uses the retriever. `rag-eval` must score at least as well as before.

### Phase 4: answer cache (D12)

- Shared read cache (ADR-012) for finished answers under D12's conditions; tests that an answer with
  history or saved medicines is never cached and that one user's answer never reaches another.

### Then: measure and decide on a paid provider (D6)

The phase results go to the owner with each provider's current prices, read from their own pages.

## Assumptions

- The Groq models in use accept a reasoning-effort setting and an output cap (to be confirmed, Q-46).
- The app clients can read server-sent events (to be confirmed, Q-47).
- The evaluation runs use the same free plans as on 2026-12-07, so results are comparable.

## Phases 2 to 4 and the RAG fixes: how they are built (owner's go-ahead 2026-12-12)

The owner stopped the phase 1 evaluation runs on 2026-12-12 and asked for phases 2, 3 and 4 and
the RAG fixes now, with every evaluation run once at the end. From the RAG problem inventory
(19 problems, reviewed at `3bac08f`) the owner chose the **safe and quick set**: no re-embedding,
no new table.

### Phase 2

- `foundation/agent_loop.py`: one LangGraph tool loop (model, tools, review, an optional last
  answer without tools). The assistant, the scan identifier and the smart-search resolver run on it.
- The review step is the application's `answer_review` (`assistant/application/review.py`): an
  empty answer, an answer with no lookup, a need or a medicine's use without a leaflet or a page,
  and an answer that cites none of what it read each get one instruction on the same messages. It
  replaces the three from-zero runs in `ask.py` and the runner's NUDGE and VERIFY turns.
- Progress: the runner reports each tool step and `ask` reports "checking the answer"; the new
  `POST /v1/assistant/ask/stream` sends them as server-sent events (`step`, then one `answer` or
  `error`). `POST /v1/assistant/ask` is unchanged. Q-47: the app reads the stream with `fetch` and
  a body reader; where the platform cannot, it falls back to the plain endpoint.
- Earlier turns: 4 at 300 characters.

### Phase 3 and the chosen RAG fixes

| # | Fix |
|---|---|
| D7 | `knowledge/infrastructure/langchain_retriever.py`: a LangChain `BaseRetriever` over `RetrievePassages`; the document tool reads through it |
| 3 | A small in-process memory of query vectors (model + text hash, 256 entries) |
| 4 | Candidates with the same text (case and spaces ignored) kept once, before reranking |
| 5 | A document query the model wrote in Arabic is turned into English search words by the small model first |
| 6, 7 | `PHARMAVIQUE_RERANK` switch; a failed reranker or embedder is logged and counted (`retrieval_stage_failed_total`) |
| 8 | The log line carries each tool's time and result count and the chunk ids the document tool returned (ids only, never text) |
| 9 | Unit tests of the retrieval contract: limit, provenance, filters, a failing reranker or embedder |
| 10 | `trust` reaches the tool output and the citation; the tool says an `unofficial_unverified` passage is a US label, not an SFDA statement |
| 11 | `source` filter on the document tool: `sfda` (the five SFDA lists) or `us_labels` |
| 12 | The passage the model reads ends at a sentence end when one is near |
| 14 | `knowledge-build` lists the rows that gave no text in `data/refresh/knowledge-empty-rows.md` |
| 15 | A full `knowledge-build` refuses to shrink a list below 60% of what is stored without `--force` |
| 16 | The word-frequency view is refreshed `CONCURRENTLY`, after the write transaction |
| 18 | `fetched_at` reaches the tool output and the citation |
| 19 | A piece identical to an earlier piece of the same document is not stored twice |

Left for later by the owner: 1, 2, 13, 17 (document versions and re-reading revised rows), the
section-aware chunker, the nightly quality job in CI.

### Phase 4

`assistant/infrastructure/answer_cache.py` over the shared read cache (ADR-012), under D12: no
earlier turns, no "compare with my medicines", key = normalized question + level + register number
+ spoken, never a user id; only answers whose every check ran; cleared by `cache-invalidate`, which
the daily refresh already runs after a load, and by `knowledge-build`.
