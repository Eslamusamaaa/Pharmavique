# Assistant evaluation: baseline report, 2026-12-03

How well the assistant finds and uses its data, measured before any improvement, in two parts:

1. **Documents (RAG)**: the embedded text of the US labels and five SFDA lists.
2. **Structured data**: the registry (names, ingredients, prices), alternatives, interactions,
   contraindications and the SFDA shortage lists, plus the coverage of that data and of the
   pictures.

Method and decisions: [ADR-027](adr/ADR-027-rag-evaluation.md). Raw results: `data/eval/rag/` and
`data/eval/facts/`. Every problem found is listed once, in order, in
[All problems](#all-problems-in-order-of-work).

## Part 1: documents (RAG)

### What was tested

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

What went wrong, by cause:

- **Retrieval missed** (the right chunk was not in the first 20 for the Arabic question): 5 of the
  12 answers that were not fully correct (Aranesp, Riacavilol, Pregabalin and Azithromycin
  documents, letrozole). The assistant then answered from other sources, mostly partly right.
- **Retrieved but not used**: Xofigo (ranked 1st, the answer was withheld by the checks after the
  model), AZILECT (ranked 2nd; the brand is not registered in Saudi Arabia, so the model went to the
  web and never searched the documents, which hold the US label under rasagiline), Lemtrada (ranked
  4th; the answer is the generic "do not stop or change your medicine" wording only), daratumumab
  (ranked 1st; the answer used the US label and web articles instead of the SFDA safety signal).
- **Wrong questions**: 2 of the 150 are wrong about their own quote ("scientific name of
  letrozole?" expects "Femara", a brand; "placebo" came out in Arabic as "المنبوذ", "the outcast").

## Part 2: structured data

### What was tested

- **Cases**: 160, built from the database with a fixed seed (`facts-eval-golden`); the expected
  answer of each comes from the same tables, so no model wrote any of them: 60 name searches (20 as
  in the registry, 20 in Arabic, 20 with two letters swapped), 20 alternatives, 20 major
  interactions, 20 contraindications, 30 shortage checks (20 listed, 10 never listed), 5 prices,
  5 ingredients.
- **Tools**: each case was run through the assistant's own tools (`build_drug_facts`, the same
  code the assistant calls), without a model.
- **Answers**: the real assistant got 30 Arabic questions (5 of each kind, such as "بكم سعر
  باكلوفن؟" or "هل فيه تداخل بين سيداكورون و فيسكور؟"), and a chat model judged each answer against
  the expected fact.

### The tools

| check | right | notes |
|---|---|---|
| name search, as in the registry | 95% first | 100% in the first 5 |
| name search, Arabic | 100% first | |
| name search, two letters swapped | **75% first** | 85% in the first 5 |
| alternatives: an identical product is called "equivalent" | **70%** | 90% are at least listed |
| interactions: a recorded major interaction is found | 100% | |
| contraindications: a shown row is returned | 100% | but see the filter below |
| shortage: listed / never listed | 100% | |
| price and ingredients | 100% | |

All tools answer in 7 to 60 ms.

### The data behind them

| what | count |
|---|---|
| registered products | 9,265 |
| with an Arabic trade name | 7,633 (82%) |
| with a price | 9,265 |
| price currency stated by the source | **0**: every price is riyal by our assumption |
| products whose every ingredient DDInter knows (sample of 1,500) | **78%** (24% of ingredients unknown to it) |
| one-ingredient products with MeDIC contraindication rows | 2,082 |
| of them, shown at least one contraindication | **709 (34%)** |
| contraindication rows shown of rows recorded | **1,169 of 7,214 (16%)** |
| shortage list rows linked to a product for sure | **498 of 723 (69%)** |
| products with a real pharmacy picture | 5,392 (3,873 have a marked placeholder) |
| real pictures whose printed text confirms the product (OCR) | 2,966 |
| real pictures whose printed strength differs from the product | **662** |

### Answers (30 Arabic questions)

| question | correct |
|---|---|
| ingredient | 5 of 5 |
| interaction | 5 of 5 |
| contraindication | 5 of 5 |
| alternatives | 4 of 5 |
| shortage | 4 of 5 |
| price | 4 of 5 |
| **all** | **27 of 30 (90%)**, median 25 s |

The three that failed:

- **Price of Erwinase (25,697.15)**: the answer named the product but no price. The number check
  after the model removed it: it does not read thousands separators, so "25,697.15" is checked as
  "697.15", which no tool returned. Confirmed by a direct call of `ungrounded_facts`; it happens for
  `25,697.15`, `٢٥٬٦٩٧٫١٥` and `25 697.15`. **Every price of 1,000 riyal or more written with a
  separator is deleted.**
- **Shortage of XYLO-MEPHA**: the tool returned "on the shortage list", but the sentence saying so
  was removed by the checks after the model; only the "this is SFDA's list" caveat was left.
- **Alternatives to Opimol**: judged wrong, but the answer is right (it lists Timoptol 0.5% and
  three more with prices). The judge was misled because every alternative is marked "needs a
  pharmacist check" (the `%` unit, problem 7). Counted as a judge error, so really 28 of 30.

The structured data is answered much better (90%) than the documents (60%): the tools return exact
records, and the assistant only has to repeat them.

## All problems, in order of work

Correctness first (an answer that hides or loses a right fact), then what the most users meet,
then coverage.

### 1. The checks after the model delete right facts

- Numbers with a thousands separator are taken apart (Erwinase price): every price of 1,000 or more
  can vanish.
- The sentence carrying the answer is removed while its caveat stays (XYLO-MEPHA shortage).
- A right answer from the first-ranked document is withheld (Xofigo).

**Fix:** read `25,697.15`, `٢٥٬٦٩٧٫١٥` and `25 697.15` as one number in `ungrounded_facts` (with a
failing test first), then look at why the claim check removed the shortage and Xofigo sentences.

### 2. The evaluation needs a human pass

2 of the 150 document questions are wrong; the document judge sees only the cited chunks, not the
registry rows or web pages, so its count of unsupported sentences (20 of 30 answers) is too high;
two judge verdicts were wrong (a made-up name answered "not found", the Opimol alternatives).

**Fix:** the owner or a pharmacist marks wrong golden questions once; the judge receives everything
the tools returned.

### 3. The text search adds nothing and costs 4 s a question

It finds the right chunk for 41 of 300 questions, almost never in Arabic, and fused with the
vector search it pushes the right chunk down (English first place 54% alone, 46% fused). One query
reads the whole table (no trigram index on `title`).

**Fix:** an English full-text index on title and text, or drop it from the fusion; measure both.

### 4. Arabic questions find the document less often

62% against 76% in English: the documents are English. In the assistant the model writes its own
search query, often in English, so the real gap may be smaller; measure the query it sends.

**Fix:** search with an English rewrite of the question as well as the question, fused.

### 5. SFDA list chunks are short and not linked to products

RMM (median 177 characters) and safety labeling (107) chunks read alike; no SFDA chunk has register
numbers, so the drug-page filter (92 to 93%) cannot reach them. The links exist already:
`catalog.source_list_links` has matched rows for DHPC (141), RMM (761) and safety labeling (263).

**Fix:** fill each chunk's `register_numbers` from the matched links and put the brand and
scientific names into the chunk text.

### 6. The assistant does not always use what it found

AZILECT (an unregistered brand: the model went to the web instead of searching the documents by the
ingredient), Lemtrada (generic wording only), daratumumab (the US label instead of the SFDA signal).

**Fix:** when a brand is not registered, search the documents by its ingredient; read the tool
calls of each failed case.

### 7. Identical products are not called equivalent

30% of products with an identical ingredient, strength and form get "needs a pharmacist check":

- the `%` unit is not read (timolol 0.25%, xylometazoline 0.05%), so the strength is "unknown";
- the strength printed in the name ("250 mg/20 ml") is checked against the registry's per-ml
  strength (12.5 mg/ml) and called a disagreement, though it is the same;
- biologics (Aranesp) are always for the pharmacist; this one is on purpose.

**Fix:** read `%` as grams per 100 ml, and compare a printed "X mg/Y ml" with the per-ml strength.

### 8. Most contraindications are hidden

The filter shows a MeDIC row only when its label sentence names the condition, says
"contraindicated" and applies to every form. It shows 16% of the rows, and 66% of the products with
rows show none. Some hidden rows are right but worded differently (alprazolam: "angle-closure
glaucoma" in MeDIC, "narrow-angle glaucoma" in the label).

**Fix:** a pharmacist reviews a sample of hidden rows; add synonyms where the hidden row is right.

### 9. Misspelt names

With two letters swapped, the right brand is first 75% of the time and in the first 5 85%. The
misses are swaps inside multi-word names ("ADOL ERCTAL", "ACID HAEMDOIALYSIS", "FOLCIUM").

### 10. Shortage rows not linked to a product

225 of 723 rows of the shortage list are linked only as "possible", so the shortage of those
products is never shown.

### 11. Interaction coverage

22% of products have at least one ingredient DDInter does not know; the assistant says so (the
`coverage` record), but those pairs are never checked.

### 12. Prices have no confirmed currency

All 9,265 prices are riyal by our assumption (`owner_assumption`); the answers say "ريال سعودي
افتراضي". SFDA does not state it.

### 13. Pictures

662 real pictures show a different strength from the product, and 3,873 products have only a
placeholder.

### 14. Arabic names with unit words

Some Arabic brand names keep unit words after cleaning ("مياكالسيك وحده دولية/").

### 15. Slow answers

Median 25 to 29 s, up to 87 s, on the free model plans; the text search (problem 3) adds 4 s to
every document search.

After these: load the 92 SFDA evaluation reports and measure them the same way.

## Running it again

```powershell
uv run python -m pharmavique.bootstrap.cli rag-eval-retrieval --label <name>
uv run python -m pharmavique.bootstrap.cli rag-eval-answers --label <name>
uv run python -m pharmavique.bootstrap.cli facts-eval-tools --label <name>
uv run python -m pharmavique.bootstrap.cli facts-eval-answers --label <name>
```

Document retrieval takes about 20 minutes (mostly the slow text search), the tools a few seconds,
and each answer run 30 to 40 minutes. Each writes a `.jsonl` with every case and a `.md` summary.
