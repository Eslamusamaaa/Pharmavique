# ADR-028: One LangGraph loop for every tool-using model call, and retrieval as a LangChain retriever

Status: accepted, 2026-12-12 (owner). Builds on ADR-025 (AI audit) and ADR-027 (RAG evaluation).
Plan: `docs/ASSISTANT_SPEED_PLAN.md`.

## Context

The same tool loop is written three ways: a LangGraph graph in the assistant, and two hand-written
`for` loops in the photo identifier and the smart search. The assistant also re-runs the whole graph
from zero up to three times from the use case when an answer lacks a source or citations. A latency
review found the time in the number and size of model calls, not in LangGraph (our own work is
about 290 ms a question). Removing LangGraph would not remove `orjson` either: `langchain-core`
brings it through `langsmith`.

## Decision

1. LangGraph stays and becomes the one way to run a tool loop: the assistant, the identifier and the
   resolver share one graph builder (model step, tools step, review step).
2. Re-asking the model is a review step inside the graph that continues the same messages; the use
   case no longer re-runs the agent.
3. LangChain stays as the client for every model provider.
4. Document retrieval is exposed as a LangChain retriever over the existing hybrid search and tables.
   The domain and application layers of `knowledge` stay framework-free.
5. The graph's steps are streamed to the clients as progress; answer text is sent only after the
   guardrails.

## Consequences

- One place for tool dispatch, error handling, step limits and progress.
- LangGraph and LangChain stay dependencies, so the `orjson` exception lives until a fixed release
  (owner: extend by one month if none by 2026-12-25).
- Every phase is gated by `facts-eval` and `rag-eval` against the 2026-12-07 runs.

## Update 2026-12-12: built

- The one loop is `foundation/agent_loop.py` (model, tools, review, a last answer without tools).
  The assistant (`langgraph_agent.py`), the scan identifier and the smart-search resolver use it.
- The review is `assistant/application/review.py`; `ask.py` runs the model once per question.
- The retriever is `knowledge/infrastructure/langchain_retriever.py` (`PassageRetriever`) over
  `RetrievePassages`; the import contracts are unchanged (only infrastructure imports LangChain).
- Steps reach the app through `POST /v1/assistant/ask/stream` (server-sent events).
- Not yet measured: `facts-eval` and `rag-eval` run once, after all phases (owner, 2026-12-12).
