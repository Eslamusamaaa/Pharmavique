# RAG evaluation: baseline report, 2026-12-03

How well the assistant finds and uses the stored documents, measured before any improvement. Method
and decisions: [ADR-027](adr/ADR-027-rag-evaluation.md). Raw results: `data/eval/rag/`.

## What was tested

- **Data**: the `knowledge.chunk` table of the local database (35,955 embedded chunks, the same as
  Neon apart from 41 chunks of the latest daily refresh): US labels (openFDA) and five SFDA lists.
- **Questions**: 150, each written by the chat model from one sampled chunk with a quote of that
  chunk as the answer (the quote is checked to be in the chunk), in English and in Arabic: US labels
  60, safety alerts 25, DHPC 20, RMM 15, circulars 15, safety labeling 15. Plus 8 questions about
  made-up medicine names.
- **Retrieval**: all 300 questions (150 in each language), against the production retriever code.
- **Answers**: the real assistant (same code, guardrails and models as the website: Groq, then
  Cloudflare, then OpenRouter), on 30 Arabic questions (5 per list) and the 8 made-up names; a chat
  model judged each answer against the source chunk.

## Results

### Retrieval: is the right passage among the 6 the assistant reads?

| | English | Arabic |
|---|---|---|
| production retriever (vector + text, fused) | 76% | **62%** |
| vector search alone | 77% | 60% |
| text search alone | 20% | **3%** |
| on a drug page (filtered by register number, US labels only) | 93% | 92% |

| list | Arabic | English |
|---|---|---|
| US labels | 80% | 92% |
| circulars | 67% | 100% |
| DHPC | 60% | 75% |
| safety labeling | 47% | 53% |
| RMM | 47% | 33% |
| safety alerts | 36% | 64% |

### Answers (30 Arabic questions)

| | result |
|---|---|
| correct | 18 (60%) |
| partly correct | 7 (23%) |
| wrong | 5 (17%) |
| made-up names: said "not found" | 8 of 8, none described |
| median time | 29 s (3 s to 87 s) |

## Problems, most important first

### 1. Arabic questions find the passage less often

62% against 76% in English. The documents are English and bge-m3 loses some meaning across
languages. Arabic is what users type.

*Caveat:* the evaluation searches with the person's question as typed. In the assistant the model
writes the search query itself, often in English, so the real gap may be smaller. Measuring the
query the agent actually sends is part of the fix.

**Fix to try:** have the model rewrite an Arabic question as a short English search query (and keep
the Arabic one), search with both and fuse; then measure again.

### 2. The text search does not help, and is the slowest part

It finds the right chunk for 41 of 300 questions, almost never in Arabic. Fused with the vector
search it pushes the right chunk down (English first place 54% alone, 46% fused). One query reads the
whole table: 4.2 s, because the `title` condition has no trigram index and a full question rarely
reaches the similarity threshold.

**Fix to try:** replace it with an English full-text search (`tsvector` with an index) on title and
text, or drop it from the fusion. Measure both.

### 3. Short SFDA list chunks with no link to products

RMM (median 177 characters) and safety labeling (107) chunks are a title and a line or two, and many
look alike ("Scientific name: X, Brand name: Y"). None of the SFDA list chunks has register
numbers, so the drug-page filter (92 to 93%) cannot help them.

**Fix to try:** put the brand and scientific names of the row into each chunk's text, and fill
`register_numbers` from the catalog's list links (`catalog.source_list_links`), so a question on a
drug page also reaches its SFDA documents.

### 4. The assistant does not always use the passage it found

Cases where retrieval put the right chunk in the first 4 and the answer still failed:

- **Xofigo** (scientific name; chunk ranked 1st): the answer was withheld as "nothing I can rely
  on". The checks after the model removed it.
- **AZILECT** (chunk ranked 2nd): the brand is not in the Saudi registry, so the model went to the
  web and never searched the documents, which have the US label under the active ingredient
  (rasagiline).
- **Lemtrada** (chunk ranked 4th): the answer is the generic "do not stop or change your medicine"
  wording and nothing from the document.
- **Daratumumab** (chunk ranked 1st): the answer used the US label and web articles instead of the
  SFDA safety signal it was asked about.

**Fix to try:** look at each run's tool calls and the guardrail that removed text; when a brand is
not registered, also search the documents by the ingredient name.

### 5. Slow answers

Median 29 s, up to 87 s on the free model plans (several model and tool rounds per question). The
4 s text search (problem 2) adds to every document search.

### 6. The evaluation itself needs a human pass

- **2 of the 150 questions are wrong**: "scientific name of letrozole?" expects "Femara" (a brand);
  the Arabic of "placebo" came out as "المنبوذ" ("the outcast"). The quote check cannot catch a
  question that is wrong about its own quote. Some questions test background sentences rather than
  facts people ask about (daratumumab: "most common cause of eye redness").
- **The judge sees only the document chunks**, not the registry rows, SFDA site or web pages the
  answer also cited. So "unsupported sentences" (20 of 30 answers) is overstated: most flagged
  sentences come from those other sources (registry names and strengths, reporting channels) or are
  safety notes. It also flagged one made-up-name answer that correctly said "not found".

**Fix:** a pharmacist or the owner reviews the golden questions once (marks wrong ones), and the
judge receives everything the tools returned.

## Order of work

1. Fix the evaluation (problem 6), so the numbers can be trusted, and re-run.
2. Text search (problem 2): quick, and it speeds up every question.
3. Arabic query rewriting (problem 1): the largest gain for users.
4. SFDA chunk names and register numbers (problem 3).
5. The answer cases (problem 4), one by one.
6. Then load the 92 SFDA evaluation reports and measure them the same way.

## Running it again

```powershell
uv run python -m pharmavique.bootstrap.cli rag-eval-retrieval --label <name>
uv run python -m pharmavique.bootstrap.cli rag-eval-answers --label <name>
```

Retrieval takes about 20 minutes (mostly the slow text search); answers about 40 minutes for 38
questions. Both write a `.jsonl` with every question and a `.md` summary to `data/eval/rag/`.
