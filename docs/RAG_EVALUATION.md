# Assistant evaluation: baseline report, 2026-12-03

How well the assistant finds and uses its data, measured before any improvement, in two parts:

1. **Documents (RAG)**: the embedded text of the US labels and five SFDA lists.
2. **Structured data**: the registry (names, ingredients, prices), alternatives, interactions,
   contraindications and the SFDA shortage lists, plus the coverage of that data and of the
   pictures.

Method and decisions: [ADR-027](adr/ADR-027-rag-evaluation.md). Raw results: `data/eval/rag/` and
`data/eval/facts/`. Every problem found is listed once, in order, in
[Root causes and final fixes](#root-causes-and-final-fixes).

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
  was removed by the phone-number check, which read "رقم التسجيل 42-222-10" as an invented phone
  number; only the "this is SFDA's list" caveat was left.
- **Alternatives to Opimol**: judged wrong, but the answer is right (it lists Timoptol 0.5% and
  three more with prices). The judge was misled because every alternative is marked "needs a
  pharmacist check" (the `%` unit, problem 7). Counted as a judge error, so really 28 of 30.

The structured data is answered much better (90%) than the documents (60%): the tools return exact
records, and the assistant only has to repeat them.

## Root causes and final fixes

The 15 symptoms first listed here were reviewed again on 2026-12-03 by reading the code behind
each one, rerunning the failed answers with every check traced, and measuring the data. Most of
them share a cause. Each fix below removes a cause for every product and every question, not for
the cases the evaluation happened to sample; none is a rule written for one medicine.

What the second look changed:

- **XYLO-MEPHA** was not removed by the model's claim check. The **phone-number check** read
  "رقم التسجيل 42-222-10" as "a number after the word رقم" and its digits `4222210` as an
  invented phone number (reproduced by a direct call). Every answer that writes an old-style
  register number after "رقم" loses that sentence.
- **Xofigo** and **Lemtrada** answer correctly when asked again. The model's claim check is not
  stable: in the baseline it deleted almost everything from these two answers. In the rerun it
  either flagged nothing or timed out after 20 s. A timeout lets the answer through with no check
  at all. So the same answer is sometimes cut and sometimes not checked.
- **RMM and safety-labeling rows are not documents.** They are list rows such as "Brand name:
  Votellaz / Risk: DRESS / Approval Date: 2025-02-17" or "Updated Section: 4.8 / Month: July 2026".
  Retrieval cannot do better on them, because they hold a fact about a product, not a passage.
- **Equivalence is lost mostly to dosage-form wording, not to `%`.** Among products with the same
  ingredients and strength, 9,328 of 27,364 pairs (34%) differ only in how the form is written:
  - "Tablet" and "Film-coated tablet": 1,403 pairs;
  - "Capsule" and "Capsule, hard": 686 pairs.

  The code compares the form as exact text, so all of these are "needs a pharmacist check".
  2,250 of the 12,131 ingredient lines (19%) also have a unit the parser cannot read: `%` 1,208,
  `g/l` 728, `mg/g`, `mmol`, `u`, `% (w/w)` and others.
- **The interaction gap is a gap in the source, not in our names.** The DDInter files we load do
  not contain dabigatran, candesartan, mometasone, gliclazide, betahistine, xylometazoline and
  others: 743 ingredients and 2,839 ingredient lines. Many of the rest are not medicines that
  interact (dextrose, water, amino acids, oils). The US-label interaction texts were fetched only
  for ingredients DDInter already knows, so they do not fill the gap either.
- **Shortage rows are ambiguous in the source.** Of the links that are only "possible":
  - 811 are rows where SFDA writes the brand without a strength or form;
  - 630 name another strength of the brand, so they are rightly not this product.

### A. One reading of numbers, units and identifiers (symptoms 1, 7, 14)

**Cause.** Numbers and units are read in five places, each with its own pattern and its own list
of units:

- the number check;
- the phone check;
- the strength parser of the equivalence rules;
- the strengths printed in a trade name;
- the unit words removed from names.

None of them reads a thousands separator (`25,697.15`, `٢٥٬٦٩٧٫١٥`, `25 697.15`) or an old-style
register number (`42-222-10`). The unit lists disagree: `%` and `وحدة دولية` are known in one place
and not in another.

**Fix.** One module in `shared_kernel`, unit tested, used by all five:

- a number reader (thousands separators `,` `٬` and thin or plain spaces between groups of three;
  decimal `.` and `٫`; Arabic-Indic digits);
- an identifier reader (10-digit and old-style `NN-NNN-NN` register numbers, recognised before
  any phone rule);
- one table of units in English and Arabic, each with its dimension (mass, volume, international
  unit, unit, mmol, radioactivity, percent) and its conversion.

Each check then compares values, not strings.

### B. Grounding that is citation-scoped and deterministic first (symptoms 1, 6)

**Cause.** After the model, a second model call lists the "unsupported" sentences, and they are
deleted. The call:

- reads up to 12,000 characters of every tool output against the whole answer;
- runs on whichever free model answers;
- deletes or keeps different sentences on different runs;
- when it times out, leaves the answer unchecked.

**Fix.** Check each sentence against the sources it cites ([n]), in two steps.

1. **Deterministic.** The names (product, ingredient, through the alias table), numbers and
   identifiers in the sentence must be in its cited records. Registry rows, shortage rows,
   interactions and prices need nothing more.
2. **Model, only for sentences from free text** (a document passage or a web page). The sentence
   is checked with its own cited passage only, and the reply is one of three verdicts per
   sentence: supported, contradicted, not in the source.

If the model step fails, the deterministic step still decides; an answer is never left
unchecked. Every removal (which check, which sentence) is recorded for the observer and the
evaluation.

**Built (2026-12-03).** The checks are scoped to all the tool output of the turn, not to each
sentence's citations: the agent renumbers citations in the final answer, so a sentence's [n] does
not name the record it came from. The rest of the plan holds, and nothing knows any medicine:

- **Quotes the code checks** (`domain/grounding.py`). The model gives one verdict per numbered
  sentence: `supported` with a quote copied from the sources, `partly`, `unsupported`, or `none`
  (no claim, such as "ask your pharmacist"). A sentence stays only when its quote really is in
  the sources (case, spacing and JSON marks aside). A `none` sentence with a strength, price or
  register number still needs a quote. A reply that skips a sentence is a failure, never
  "supported".
- **Only the wrong clause goes** (`domain/clauses.py`). Models join a sourced fact and one from
  memory in one sentence ("the scientific name is X, and it is used for Y [1]."). The claim
  check (`partly`, with the clause to remove) and the uses check now cut that last clause and
  keep the rest with its citation. A cut is made only when the text really is the last clause
  (after a comma or semicolon, before only citations); otherwise the whole sentence goes.
- **Names with no model** (`without_unknown_names`). An English word inside an Arabic sentence,
  or a capitalised word inside an English one, must be in the tool output, the question or the
  conversation, as written or as another form of the same word (a shared stem of 7 letters or
  more, "premedication" for "Premedicate"). A shorter word must match exactly. This check runs
  even when the model check fails.

Re-tested live on the questions that failed: Xofigo (3 of 3 right, was withheld or cut), Lemtrada
infusion reactions (kept, was cut), the Erwinase price and the XYLO-MEPHA shortage (kept).

### C. Retrieval built for the documents we have (symptoms 3, 4, 5, 6)

- **Text search.** It compares a whole question with a 1,200-character chunk by trigram
  similarity. This scores near zero by construction and reads the whole table (4.2 s).

  **Fix.** Replace it with Postgres full-text search:
  - an English `tsvector` of title and text, as a generated column with a GIN index;
  - queries through `websearch_to_tsquery`, ranked with `ts_rank_cd`;
  - run in parallel with the vector search.
- **Arabic questions.** The chunks are English.

  **Fix.** `search_documents` takes an English query. The model already writes the query: the
  tool description asks for English medical terms, and the evaluation records the query it
  sent. The retriever fuses the vector search of the user's words with the vector and full-text
  searches of the English query.
- **SFDA lists.** The links already exist (`catalog.source_list_links`): DHPC 141, RMM 761,
  safety labeling 263 matched.

  **Fix.** `knowledge-build` fills each chunk's register numbers from the matched links, through
  the catalog's contract. RMM and safety-labeling rows also become facts on the product
  ("SFDA risk-management measure: DRESS, 2025-02-17"), returned by `drug_details` the same way
  shortage is, because they are facts and not passages.
- **A brand that is not registered here** (AZILECT).

  **Fix.** When `search_drugs` finds no registered product, the tool itself looks the name up in
  the US labels. They name their brands, so the tool returns the ingredient and its passages,
  whatever the model decides to do next.

**Built (2026-12-03).** Nothing in it names a medicine or a list row, so a product or document
added or removed needs no change.

- **Word search.** Each chunk has a stored `tsvector` (migration `knowledge_0004`, reversible; in
  `knowledge.chunk_search` since 2026-12-06, so adding it does not rewrite the chunk table):
  title above text, with both the English and the Arabic stemmer, because part of the SFDA lists is
  Arabic. A GIN index serves it. A question is not a phrase, so its words are joined by OR, and
  `ts_rank_cd` ranks first the passages that hold more of them, closer together.
- **Vector search.** The HNSW index stopped at its first 40 candidates, which lost the right
  passage behind other models' vectors. `hnsw.ef_search` is now 200.
- **Arabic questions.** `search_documents` asks the model for English search words. The user's own
  question is searched by meaning beside them, and the three rankings are fused. The word search
  counts half: at equal weight it pushed the right passage out of the first 6 for one English
  question in ten.
- **SFDA lists.** `knowledge-build` gives each list chunk the register numbers its row is linked
  to, through the catalog's contract. A link counts when it names the product, or names its
  substance by name ("letter names metformin"). A link that may be another brand is left out. Now
  numbered: DHPC 773 of 819 chunks, safety alerts 1,370 of 1,739, RMM 349 of 584, safety
  labeling 108 of 241. Circulars have none, because all their links are uncertain.
- **Facts on the product.** `drug_details` returns `sfda_notices`: the rows of the RMM, safety
  labeling, DHPC, safety-alert and circular lists linked to the product. Each row's cells come
  with its source, and `about` says whether it concerns "this product" or "its active
  ingredient". Product rows come first, at most 12.
- **A name the registry does not have.** When no `search_drugs` row matches the name (`exact` or
  `longer_name`), the tool looks up the name's brand part as a whole phrase in the documents. It
  returns up to 3 passages, each marked as naming a medicine that is not registered under that
  name. AZILECT now returns three rasagiline label passages in the same tool call.

Retrieval, hit@6 on the same questions (two marked wrong are left out):

| search | before | after |
|---|---|---|
| vector, English | 77% | 83% |
| text, English | 20% | 31% |
| text, Arabic | 3% | 16% |
| fusion, English | 76% | 79% |
| fusion, Arabic question with the model's English words | 62% | 78% (hit@20 89%) |

**Second round (2026-12-06).** The owner asked for more than 78%. The 33 Arabic misses were read
one by one. 5 were scoring errors, because another piece of the same document held the answer.
In 12, the right document came back, but the 6 places went to neighbouring pieces of the same
section. In 12, US label pieces (32,281 of 35,955) filled the places for a question about an SFDA
notice. A few more were drug names that counted no more than "patient" (in 68% of the pieces),
or pieces of OCR noise and contact details. Changes, each measured on the same questions:

1. **Scoring by content.** A passage now counts when it is of the question's document and holds
   the quote. For a quote of 12 or more words, holding half of it is enough, because a chunk
   boundary may cut it. The score no longer depends on how the documents are cut.
2. **What the assistant reads.** The documents tool gives the model 4 passages of 800 characters,
   because a larger call is refused by the free model plans. The passages were cut from their
   start, so 29 of the 150 answers ended after character 800 and were never shown. The model now
   gets the 800 characters holding most of the query's words. Neighbouring pieces of one section
   are joined and take one place. A new evaluation mode, `read`, scores exactly this.
3. **Rare words weigh more.** The word search weighs each word by the BM25 inverse document
   frequency. It reads this from `knowledge.word_frequency`, a materialised view (migration
   `knowledge_0005`) that the chunk store refreshes after every change. The Arabic stemmer is used
   only for Arabic words, because it keeps English stop words. The word search alone went from
   31% to 93% (English, hit@6).
4. **Equal weight.** The word search now counts as much as the search by meaning. Weight 2 scored
   higher still, but the evaluation's questions borrow their passage's words, which favours the
   word search, so the weight is not tuned past equal.
5. **Reranker.** Cloudflare Workers AI's `bge-reranker-base` reads the English search words with
   each of the 20 candidates, and the candidates are ordered by its score. It runs on the account
   that makes the embeddings and is free within the daily allowance: 10,000 neurons, shared with
   the embeddings and the Gemma backup, at about 2 per question. It adds 0.3 s to a question
   (0.4 s at the 90th percentile). If it fails, the search order is kept. It reads English, which
   is why it gets the model's English words.

The answer in what the assistant reads (4 passages of 800 characters), same questions:

| step | Arabic | English |
|---|---|---|
| before (first 800 characters of the first 4) | 77% | 77% |
| 2. the part holding the query's words, neighbours joined | 78% | 80% |
| 3. rare words weigh more | 84% | 86% |
| 4. equal weight | 86% | 92% |
| 5. reranker | **95%** | **95%** |
| answer in the first passage, after step 5 | 76% | 77% |

After step 4, step 2 makes no difference on its own (86% and 91% against 86% and 92%). It is kept
for the answers past character 800, which the reranker also brings forward. Weakest now: safety
alerts 88% and DHPC 90%. Rerankers on a real user's Arabic wording are not measured: the evaluation
gives the reranker the question's English wording, and the model writes shorter search words.

**The last eight misses (2026-12-06).** Three more changes were looked at, and none was made:

- **A reserved place for SFDA notices** (when all 4 places are from one list, the best passage of
  another list takes the fourth). Measured: it changed none of the 297 results. Where US labels
  fill the places (Olaparib, safety-alert-021), the SFDA notice is not among the 20 candidates at
  all; in the other SFDA misses the notice is already in the 4.
- **Removing OCR noise.** Each of the 666 OCR pieces was scored by the share of words mixing
  scripts or holding letters outside Latin and Arabic. Two score above 5% and none above 10%; the
  scanned letters read as English with a few broken words. Nothing to remove.
- **Removing contact-detail pieces** (694 SFDA pieces name the toll-free number 19999 or the
  pharmacovigilance email). It would remove answers: "How can I report adverse effects for
  Riacavilol?" (dhpc-003) is answered by the contact details. Not removed.

What the eight are: two are scoring misses, because the passage given holds the answer in other
words ("QTc prolongation has been reported with Kytril" for the quote "Risk of QTc prolongation";
"Thioguanine and the risk of Arthralgia"). One question is wrong: safety-alert-018 asks for the
toll-free number, which every alert repeats. One is the 800-character cut: the Riacavilol letter's
window went to the company's address in Arabic, not the reporting paragraph after it. Four are
ranking misses, where the passage is not among the 20 candidates or the reranker puts it fifth or
lower (carvedilol dizziness, mometasone, fentanyl with benzodiazepines, Olaparib).

### D. Equivalence (symptom 7)

1. **Units.** Use the unit table of A:
   - `g/l` becomes `mg/ml`;
   - `% (w/v)` becomes g per 100 ml;
   - `mg/g` and `% (w/w)` are compared as mass per mass;
   - a plain `%` is compared only with another plain `%` of the same form family.

   Nothing is converted across dimensions.
2. **Dosage forms.** Replace the exact-text rule with one table that gives each of the 191
   registry forms its administration, basic form and release, on the EDQM Standard Terms model:
   - "Tablet", "Film-coated tablet" and "Coated tablet" are one family;
   - "Prolonged-release tablet" is a different release, so not equivalent;
   - "Capsule" and "Tablet" are different forms, so possible, pharmacist check.

   This is a medical rule, so a pharmacist reviews the table once before it is used.
3. **Strength printed in the name.** A printed "250 mg/20 ml" is compared with the registry's
   per-ml strength after normalising both, not as text.

**Built (2026-12-03).** Nothing in it names a product, and a new form or unit written with known
words needs no change:

- **Units** (`substitution/domain/strength.py`, read in `application/compare.py`). Every unit has
  a dimension and a factor: mass, volume, international unit, unit, mmol, mEq, activity (kBq), and
  percent. A strength is an amount, or an amount per another of any dimension: g/l is mg/ml,
  `% (w/v)` is g per 100 ml, `% (w/w)` and mg/g are mass per mass. A unit with no factor (LfU,
  PFU, "ELISA unit") is its own dimension and compares only with itself. Two strengths in
  different dimensions are "unknown", never "different". "µ" alone is not read. Readable
  ingredient lines went from 10,428 to 11,876 of 12,131.
- **Forms and routes** (`substitution/domain/forms.py`). A form is read word by word into its
  parts (basic form, release, kind, site, use, container, shell). It is not read from a list of
  the 191 strings. A form with a word not in the dictionary is not read (4 of 190 forms, 11
  products). Routes are read the same way, so "Ocular use" is "Ophthalmic use". How every
  registry form reads is in `docs/DOSAGE_FORMS.md`, for the pharmacist's review.
- **Names** print an amount in a volume: "250 MG/20 ML" is read as 12.5 mg per ml.

Results:

| | before | after |
|---|---|---|
| alternatives (tools evaluation) | 14 of 20 equivalent | 18 of 20 |
| same-ingredient pairs "equivalent" | 14,759 | 18,433 |
| same-ingredient pairs "possible" | 21,313 | 9,983 |

The pairs counted are all pairs within each ingredient set, up to 150 products per set. The two
left are ARANESP registered twice. The registry writes its strength as "20 µ/ml", while the name
says 20 mcg in 0.5 ml. It is also a biologic, so "needs a pharmacist check" is the right answer,
and those two golden cases are wrong.

### E. Contraindications (symptom 8)

**Cause.** About 20 sentence patterns decide whether a MeDIC row is shown. A row whose condition is
worded differently from the label ("angle-closure" against "narrow-angle glaucoma") is hidden.

**Fix.** Show a row when the condition, or one of its synonyms from its MONDO id (MeDIC gives the
id; MONDO is an open ontology), appears in the **contraindications section** of a US label of the
same route as the Saudi product. The section itself says "contraindicated", so the sentence
patterns are no longer needed. A pharmacist reviews a sample of the rows shown and hidden, before
and after.

**Done in part (2026-12-06).** Why the 7,214 rows were hidden, measured: the label text did not
name the condition, 3,530 (49%); a sentence rule (one route, one group of patients, a hedge), 1,481
(21%); a product used on the skin, eye, nose or by inhalation, 998 (14%); a more specific condition
named, 41. The first is fixed with MONDO's exact synonyms (ADR-008, update 2026-12-06): rows shown
1,169 → 1,505 (16% → 21%), products with at least one 709 → 782. The sentence and local-use rules
are left as they are: they hide rows on purpose. The US-label section by route is not done. The
rest of the first group are rows where MeDIC's mapping names a condition the label does not say in
any wording MONDO knows; they stay hidden. The pharmacist's review of a sample is still to do.

### F. Name search (symptom 9)

**Cause.** One trigram score over the whole name. A swap inside a short word ("FOLCIUM") or in one
word of a longer name ("ADOL ERCTAL") loses most of its trigrams.

**Fix.**
- Candidates come from trigram and word-level similarity (`strict_word_similarity`) together.
- They are ranked by edit distance per word (Damerau-Levenshtein, `fuzzystrmatch`).
- An abbreviation table is learned from the registry itself ("SOD." for "SODIUM").
- The golden set gains more kinds of typing error (a missing or extra letter, Arabic letters
  that sound alike).

**Done (2026-12-06).** Not as planned: the trigram candidates already held the right name (for
the misspelt cases its score was 0.27 to 0.70), only ranked below names sharing more letter
triples, so no new candidate search or abbreviation table was needed. A hit whose name the query
spells with a slip in a word (two letters swapped, one missing, extra or wrong; counted by edits,
word by word, in order) now scores 0.85, as an Arabic name typed with other long vowels does:
found, never confident on a scan. A word the registry has is taken as written, and a slip that
fits two names counts for neither. Misspelt names in this evaluation: first right 75% → 95%, in
the first 5 85% → 100%. The two left in second place are ties between products with the same
name, and one is a slip across a space ("MIKOZA LVAG" for "MIKOZAL VAG"). Measured on 300 registry
names with each kind of slip, and the rules, in ADR-003 (update 2026-12-06). The golden set was
not changed: the other kinds of slip were measured on the registry instead. Arabic letters that
sound alike are not handled yet.

### G. Interactions (symptom 11)

**Fix.**
- Fetch the US-label interaction section for every ingredient of the catalog, not only those
  DDInter knows.
- When DDInter has no record for an ingredient, `check_interactions` looks for the other
  ingredient's name (with aliases) in that section and answers "the US label mentions an
  interaction; its severity is not graded", cited.
- Nutrients and vehicles (dextrose, water, electrolytes, amino acids) are marked "not assessed"
  instead of "unknown".
- What no source covers (etoricoxib is not sold in the US) stays "not covered", said plainly.

**Done in part (2026-12-06).** The US labels were already fetched for every ingredient (3,398
label files), so the first point needed nothing. Measured on the registry: DDInter has no record
for 695 of its ingredient names; 113 of them have a US label with a drug-interactions section.
When a pair has no DDInter record because DDInter lacks one of the two, the check now reads both
labels' sections; the first that names the other ingredient (with its aliases, as a whole word)
gives a finding of kind `label_mention`, source `dailymed`, no severity, the label's sentence as
written and its DailyMed page. A sentence that says there is no interaction or no dose change, a
name used as a measure or a class ("calcium channel blocker", "prothrombin time", "serum
potassium") and the solvents water, dextrose and sodium chloride do not count. Result: 453
ingredient pairs found, and 96 of the 695 ingredients have at least one. "rifampicin" was added
to the aliases (its US name is rifampin). No migration: the sections are the stored label chunks.

Not done: the other 582 ingredients have no US label section (not sold in the US, such as
etoricoxib, vildagliptin, betahistine; or nutrients and amino acids). They stay in `unmatched`,
and marking nutrients "not assessed" needs a classification the registry does not give (no ATC
code). Wrong or missed mentions are possible; a pharmacist's look at a sample is still to do.

**Reviewed (2026-12-06).** Two random samples of 50 mentions were read by hand. The first had 12
wrong, the second 9. Rules that know no medicine now skip:
- a sentence cut where two stored label pieces meet;
- other wordings of "no change" and "no effect on";
- a laboratory test;
- a name that is part of another term ("calcium free", "calcium ions", "FLUDARABINE PHOSPHATE");
- a pair where one name contains the other.

The rest needs the sentence's meaning. A language model's answers hide a sentence it judged not
about the two used together: 79 answers so far, from the two samples. On the second sample, which
is now a unit test, the rules alone show all 41 right mentions and 3 of the 9 wrong ones. With the
model's answers they show 40 right and no wrong one (ADR-008, update 2026-12-06).

### H. Shortage (symptom 10)

**Fix.** Show the "possible" links with their reason instead of hiding them, for example: "SFDA
lists FABRAZYME as in shortage without saying which strength". The matching rules stay; they are
right.

**Done (2026-12-06).** A row of the current shortage list that names the brand with no strength or
form now gives the status `possibly_listed`:
- The API returns the row with `why` ("SFDA lists FABRAZYME as in shortage without saying which
  strength or form, so it may or may not be this product"), a note that sends the reader to the
  pharmacist, and the products with the same active ingredients.
- The assistant gets kind `shortage_possible` with the same `why`. Its rule 9 says to never call
  such a product short.
- The drug page shows "يمكن يكون هذا الدواء ضمن قائمة النواقص" with the brand name and the reason.

On the local database this is 714 products from 207 rows of the current list, all of them hidden
before. A link to another strength of the brand, or one naming only the substance, stays hidden.

### I. The evaluation itself (symptom 2)

Every fix above is measured with it, so it comes first.

- **Record the full run** of each case: the tool calls with their arguments, what each returned,
  the model's own text, and what each check removed.
- **Give the judge everything** the tools returned, not only the cited chunks.
- **Ask each question three times**, because answers are not stable (Xofigo), and report how many
  of the three agree.
- **Mark wrong golden questions** in a review file kept with the golden set (two are known).

### J. Decisions for the owner (symptoms 12, 13, 15)

- **Currency.** SFDA does not state it. It stays an assumption until an SFDA document says it;
  only then does it become `source_stated`, cited.
- **Pictures.** 662 real pictures show a strength that differs from the product. Either they are
  replaced by the generated card until reviewed, or they are shown with a note.
- **Speed.** It is measured from the traces of I. Expected gains:
  - the full-text search (C) saves about 4 s per document search;
  - the deterministic grounding (B) removes the second model call from most answers.

### Order of work

1. I (traces and repeated runs), so each fix is measured.
2. A (numbers, units, identifiers).
3. B (grounding).
4. D (equivalence).
5. C (retrieval).
6. F (name search).
7. E (contraindications).
8. G (interactions).
9. H (shortage).

Each fix starts with a failing test and ends with both evaluations run again against this
baseline. After them: load the 92 SFDA evaluation reports and measure them the same way.

## Running it again

```powershell
uv run python -m pharmavique.bootstrap.cli rag-eval-retrieval --label <name>
uv run python -m pharmavique.bootstrap.cli rag-eval-answers --label <name>
uv run python -m pharmavique.bootstrap.cli facts-eval-tools --label <name>
uv run python -m pharmavique.bootstrap.cli facts-eval-answers --label <name>
```

Document retrieval takes about 20 minutes (mostly the slow text search), the tools a few seconds,
and each answer run 30 to 40 minutes. Each writes a `.jsonl` with every case and a `.md` summary.

## 2026-12-06: the same retrieval in less room

The vectors are stored at half precision and the search words in their own table, so the database
fits Neon's free plan (ADR-006, update 2026-12-06). On the same questions (`after-room`), what the
assistant reads kept MRR 0.84 in both languages, and English hit@6 went from 95% to 94% (one
question). The search by meaning alone gained 1 to 2 points.

## 2026-12-06: after fixes A to H (`final-20261206`)

Measured on the code before the QA fixes of the same afternoon (line breaks, triage of questions
naming a medicine, citations asked for again), with one attempt per question.

### The tools

| check | 2026-12-03 | 2026-12-06 |
|---|---|---|
| search, misspelt | 75% | 95% |
| alternatives | 70% | 90% |
| search in English and Arabic, interaction, contraindication, shortage, price, ingredient | 95 to 100% | 95 to 100% |

### Answers on structured data (30 questions)

| question | 2026-12-03 | 2026-12-06 |
|---|---|---|
| alternatives | 4/5 | 3/5 (2 partial) |
| interaction | 5/5 | 5/5 |
| contraindication | 5/5 | 5/5 |
| shortage | 4/5 | 4/5 |
| price | 4/5 | 5/5 |
| ingredient | 5/5 | 4/5 |
| median seconds | 25.0 | 18.2 |

26 of 30 right (87%), the same as on 2026-12-03 in total. Not right: `alternatives-064` and
`alternatives-065` (partial), `shortage-125` (answered "resolved") and `ingredient-156` (answered
"nicotine"); the four are to be read against their golden answers before any change.

### Answers on documents (30 questions and 8 made-up names)

| | 2026-12-03 | 2026-12-06 |
|---|---|---|
| correct | 18/30 (60%) | 19/30 (63%) |
| partial | 7/30 | 11/30 |
| wrong | 5/30 (17%) | 0/30 |
| answers with an unsupported sentence | 20/30 (67%) | 14/30 (47%) |
| the source passage cited | 10/30 | 10/30 |
| made-up names described anyway | 1/8 | 0/8 |
| median seconds | 28.9 | 40.9 |

By list: SFDA circulars fell from 4/5 to 1/5; RMM rose from 2/5 to 4/5, US labels from 2/5 to
3/5 and safety alerts from 3/5 to 4/5.

**The claim check did not run on 29 of the 30 document answers.** It is given 20 seconds; run
again on two of these answers it took 29.8 s and 33.2 s, and the second answered broken JSON. On
structured data, with shorter sources, it failed once in 30. So the 47% of document answers with an
unsupported sentence were left to the checks that need no model (names, numbers, rules).

**Fixed the same day.** Timed model by model: Groq was rate limited after the answer, Nemotron used
its 25 s and was cut off on 5 of 6 checks, and Gemma on Cloudflare judged in 3 to 8 s but sometimes
copied a source into a quote without escaping it (broken JSON; asked again, it answered clean JSON).
Now a reply that does not parse moves to the next model, the chain is asked once more when every
model broke it, the check waits 12 s instead of 25 s on a backup that is not last, and it has 60 s
instead of 20 s. Run again on the 38 recorded document answers, one after the other: the check ran
on 36 (was 9), median 16.8 s, slowest 60 s; one broken JSON twice and one timeout.

### The claim check removed supported sentences (2026-12-07)

Once it ran, the check cost answers: on the same questions, facts fell from 26/30 to 24/30 right
and documents from 19/30 right and 0 wrong to 16/30 and 7 wrong (runs `answers-20261206-1926-
fulltest` and `answers-20261206-1949-fulltest`). In 11 of the 13 wrong answers the model had judged
the core sentence "supported", and the code that looks its quote up in the sources rejected it:

- **A line break of the JSON text.** The tool outputs are JSON text, where a line break is a
  backslash and an "n": "relationship\nbetween" became "relationship nbetween", so no quote across a
  line of an SFDA alert was ever found (rosuvastatin).
- **A quote made of pieces of one source.** The model copied the register number, the English name
  and the ingredient and left out the Arabic name between them (HYMPAVZI), or joined two rows of
  the signals table. Such a quote now counts when its pieces are copied text of one source, at
  most one piece per four words; the pieces the model marks apart ("...", a line break) each count
  when all are in that source. Single words picked across a page, or pieces of two sources, do not.
- **A backslash** of a name ("ZERTAZINE 5MG\5ML", two backslashes in the JSON text).
- **A clause copied with the comma before it**: the clause was not found as the last clause, and
  the whole sentence went instead of the clause.
- **Gemma copied the answer sentence as its quote** ("المادة الفعالة في ليكارب هي كربونات
  الليثيوم" instead of `"ingredients":["LITHIUM CARBONATE"]`). The prompt now says a quote is never
  text of the sentences, with that example.

Replayed on the recorded answers, Gemma on Cloudflare (the model that judges when Groq is rate
limited): on the 9 facts answers that lost sentences, 14 of 18 sentences were removed before the
prompt change and 7 of 16 after, and every core sentence (the ingredient, the interaction and its
severity) stayed; what still goes is what the model added from memory ("lithium regulates mood").
On 15 document answers, 17 of 37 before and 18 of 37 after (one broken JSON each way): the HYMPAVZI,
rosuvastatin, Cellcept, azithromycin and midazolam answers now keep their sentences. Not measured:
the full answer evals, because Groq's daily token limit was used up on 2026-12-07.

**The quote lookup removed (owner, 2026-12-07).** The model's verdict now decides alone: no code
looks its quote up in the sources afterwards, and a sentence it calls "none" stays even with a
number in it. Instead the prompt holds the model to the sources: nothing from its own knowledge (a
true fact no source states is "unsupported"), and a sentence it is unsure of is "unsupported".
Replayed with Gemma on the same 9 facts answers: 8 of 18 sentences removed, every core sentence kept
(the ingredient, the interaction and its severity); the removed ones are what the answer added from
memory ("lithium regulates mood", how two drugs raise serotonin). What the lookup used to catch and
now rests on the model: a sentence it calls supported while quoting the answer itself (Lescol XL,
"fluvastatin" in no source, 2026-12-06).
