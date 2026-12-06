# ADR-027: RAG evaluation: golden questions from our own chunks, retrieval ranks, judged answers

Status: accepted, 2026-12-03. Builds on ADR-006 (pgvector and document chunks) and ADR-025 (AI audit).

## Context

The assistant answers from 36,000 embedded chunks (US labels and five SFDA lists), but nothing
measured how often the retriever finds the passage that answers a question, or how good the answers
are. The owner asked for that measurement before loading more documents, so that any change (a new
list, a new model, a search change) can be compared against a number.

## Decision

Three commands in `bootstrap/rag_eval_cli.py`, with the scoring rules in
`knowledge/domain/evaluation.py` (unit tested). Everything is written under `data/eval/rag/`.

1. **`rag-eval-golden`**: 150 chunks sampled by a fixed seed, per list in about the share users meet
   (US labels 60, safety alerts 25, DHPC 20, RMM, circulars and safety labeling 15 each). For each,
   the chat model writes one question in English and the same in Arabic, and quotes the part of the
   chunk that answers it. **The quote must be in the chunk** (spacing and case aside), or the
   question is dropped, so no question rests on a fact the model invented; a question that already
   contains a long quote is dropped too (it would test string matching, not retrieval). Relevant
   chunks: the source chunk, any chunk with the same text, and any chunk of the same medicine or
   document (the title before its colon) that contains the quote. Eight questions use made-up
   medicine names (checked against the registry); the right answer to them is "not found".
2. **`rag-eval-retrieval`**: for both languages, the rank of the first relevant chunk in the vector
   search, the text search, their fusion (the production retriever) and the fusion filtered by the
   register numbers of the chunk (a question asked on a drug page). Reported: hit@1, 3, 6 (what the
   assistant receives) and 20, and MRR, overall and per list.
3. **`rag-eval-answers`**: the real assistant (`build_assistant`, the same wiring as the API) gets a
   sample of the Arabic questions, spread over the lists, and the made-up names. The chat model
   then judges each answer against the source chunk and the chunks it cited: correct / partial /
   wrong, the sentences no source supports, whether the source chunk was cited; for made-up names,
   whether it said "not found" and whether it described the medicine anyway. Slow on purpose (a
   pause between questions) because of the free model limits.

The golden file is committed with its seed, so later runs are compared on the same questions.

## Baseline, 2026-12-03 (local database, same data as Neon)

| search | hit@1 | hit@3 | hit@6 | hit@20 | MRR |
|---|---|---|---|---|---|
| vector, English | 54% | 69% | 77% | 83% | 0.62 |
| vector, Arabic | 39% | 54% | 60% | 67% | 0.47 |
| text, English | 11% | 17% | 20% | 24% | 0.15 |
| text, Arabic | 3% | 3% | 3% | 3% | 0.03 |
| fusion (production), English | 46% | 63% | 76% | 85% | 0.57 |
| fusion (production), Arabic | 39% | 55% | 62% | 69% | 0.48 |
| fusion on the drug page, English (US labels, 60) | 55% | 87% | 93% | 100% | 0.70 |
| fusion on the drug page, Arabic (US labels, 60) | 53% | 82% | 92% | 97% | 0.68 |

What it shows:

- **Arabic questions find the passage less often** than English ones (hit@6 62% against 76%): the
  documents are almost all English, and bge-m3 crosses languages with a loss.
- **The text search adds almost nothing and costs the most.** It finds a relevant chunk for 41 of
  300 questions, almost none in Arabic (the chunks are English), and fusing it in lowers the first
  rank in English (hit@1 54% to 46%). One query reads the whole table (4.2 s measured: the `title`
  condition has no trigram index and a full question rarely reaches the similarity threshold).
- **On a drug page retrieval is good** (hit@6 92 to 93%): the register-number filter does the work.
  The SFDA list chunks have no register numbers, so this applies to the US labels only.
- **Weakest lists**: RMM (hit@6 33 to 47%), safety labeling (47 to 53%) and Arabic safety alerts
  (36%). RMM and safety labeling chunks are short (median 177 and 107 characters) and many read
  alike.

Answers (30 Arabic questions, 5 per list, and 8 made-up names): 18 correct, 7 partly correct, 5
wrong; all 8 made-up names answered "not found" with nothing invented; median 29 s. Each failure
and the order of fixes are in [RAG_EVALUATION.md](../RAG_EVALUATION.md).

Known limits of this first version: 2 of the 150 generated questions are wrong about their own
quote, and the judge sees only the document chunks an answer cited (not the registry rows or web
pages), so its count of unsupported sentences is too high. Both are the first things to fix.

## Addition, same day: the structured data

The owner asked to measure the rest of what the assistant reads. `bootstrap/facts_eval_cli.py`
builds 160 cases from the database with a fixed seed (name searches, alternatives, major
interactions, contraindications, shortages, prices, ingredients), whose expected answers come from
the same tables, so no model writes them. `facts-eval-tools` runs them through the assistant's own
tools (`build_drug_facts`, split out of `build_assistant` for this) and reports data coverage;
`facts-eval-answers` asks the real assistant 30 of them in Arabic and has the chat model judge each
answer against the expected fact. A contraindication case expects a row the tool shows (the tool
hides rows on purpose); how many it hides is reported on its own.

Baseline: the tools are right 70 to 100% (alternatives and misspelt names lowest), the answers 27 of
30. The failures found, in both parts, are listed in order in the report.

## Addition, same day: traces, repeated attempts, a review file

The second look at the failures (the report's "Root causes") showed that the answer alone hides
why it failed: a phone-number check, not the claim check, removed the XYLO-MEPHA sentence, and
Xofigo was right when asked again. So both answer evaluations now:

- record the **trace** of each answer through an `AnswerTracer` port that `AskAssistant` calls
  when one is given (production passes none): the model's own text, each tool call with its
  arguments, what each check after the model removed (by name), and the checks that could not
  run. What the tools returned goes to a separate `*-evidence.jsonl` kept on the machine only
  (large).
- give the **judge everything the tools returned**, not only the cited chunks, and tell it that a
  caveat the tools state ("needs a pharmacist check") is not a hedge.
- ask each question **three times** (`--repeats`) and report the cases right every time, never
  right, and judged differently between attempts.
- leave out golden questions a person marked as wrong in `review.jsonl`, in their language (two
  so far).

## Addition, same day: grounding by checked quotes

The traces showed that the claim check, asked for a bare list of unsupported sentences, kept or
removed different sentences on each run. It now gives one verdict per sentence, with a quote that
the code looks up in the sources. It can also cut only the last clause of a sentence that mixes a
sourced fact with one from memory, and the uses check cuts the same way. A model-free names check
removes a sentence holding a name no source or question contains. Details are in the report,
root cause B. The checks know no medicine, so new or removed products need no change.

## Addition, same day: equivalence read by parts

The equivalence rules compared the dosage form and the route as exact text, and read four units.
They now read:

- every unit into a dimension and a factor, and compare strengths only within one dimension;
- every form and route word by word into its parts.

The table of how each registry form reads (`docs/DOSAGE_FORMS.md`) is a pharmaceutical rule, for
a pharmacist to review. Until then this is a proof of concept, as the owner decided. Details are
in the report, root cause D.

## Addition, same day: retrieval for the documents we have

The retrieval changed in four ways:

- The trigram text search is replaced by a stored English and Arabic full-text vector with a
  GIN index (`knowledge_0004`; numbered `knowledge_0003` until 2026-12-06, see
  docs/DEPLOY_VERCEL_NEON.md, "Room on Neon").
- The HNSW scan reads 200 candidates.
- The model's English search words are searched beside the user's own question.
- The SFDA list chunks carry the register numbers their rows are linked to (by product, or by
  substance name).

`drug_details` returns the linked SFDA notices as facts. `search_drugs` returns the passages that
name a medicine the registry does not have. On the same questions, Arabic hit@6 went from 62% to
78%. Details are in the report, root cause C.

## Addition, 2026-12-06: scoring by content, and what the assistant reads

Retrieval is scored by content. A passage counts when it is of the question's document and holds
the quote (half of a long one), so re-cutting the documents does not break the golden file. The
new `read` mode scores what the assistant is given: 4 passages of 800 characters.

Three changes raised it from 77% to 95% for both languages:

- Each search word weighs by its rarity (BM25 inverse document frequency, read from the
  `knowledge.word_frequency` view, migration `knowledge_0005`).
- The word search counts as much as the search by meaning.
- Cloudflare's free `bge-reranker-base` orders the 20 candidates. It uses the same account as the
  embeddings and adds 0.3 s; if it fails, the search order is kept.

Each passage is now cut to the part that holds the query's words, with neighbouring pieces
joined. Details are in the report, root cause C, second round.

## Consequences

- Any change to retrieval or to the stored documents is measured with the same two commands before
  and after; the evaluation-reports list (92 SFDA reports) is the next one.
- The judge is a chat model from the same chain as the assistant, so it may share its blind spots;
  the owner reviews a sample of the golden questions and verdicts by hand.
- The numbers are a measure of our retrieval on our own text. They do not prove an answer is
  medically right; the guardrails (ADR-025) still apply to every answer.
