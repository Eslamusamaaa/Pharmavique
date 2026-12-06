# ADR-008: a separate `interactions` context for drug-interaction checks

Status: accepted, 2026-11-21 (owner asked for interaction checks for pharmacist, patient and assistant).

## Context

The app needs to say "these two medicines have a recorded interaction", "these two contain the same
ingredient" and, later, drug-food and drug-condition notes. The data comes from outside sources
(first: DDInter 2.0, 234,757 drug pairs with a severity rating), not from the SFDA registry.

## Decision

- A new context `interactions` with its own schema `interactions` (table `pair`), its own migration
  branch and the usual layers. It owns nothing of the catalog.
- Products are matched to the source by **active ingredient name**, never by trade name. The
  registry's ingredient lists are already split per ingredient. `domain/names.py` turns a registry
  name into the keys to look up: as written, without brackets, without salt or ester words
  (`AMLODIPINE BESILATE` gives `amlodipine`), and under the spelling the sources use
  (`PARACETAMOL` gives `acetaminophen`). The registry's own name is never changed.
- The check lives in `application/check.py` behind a store port. The catalog is read in the
  composition root (`bootstrap/api_interactions.py`), not inside the context.
- A finding carries its source and the severity **as the source rates it**. Duplicates (same base
  ingredient in two products) come from our own registry data and carry no source.
- Ingredients the source has no record of are returned as `unmatched`. The report is never
  complete: `complete` is always false, so "nothing found" is never "safe".
- No dosing, no "stop" or "switch": the API states what a source records and the pharmacist or
  doctor decides.
- Source rows are stored with provenance and `trust = unofficial_unverified`.

## Consequences

- More sources (drug-food and drug-disease from DDInter, label text for the assistant) plug in as
  further loaders into the same schema or as chunks in `knowledge`.
- Coverage is bounded by name matching: on 2026-11-21, 921 of 1,673 distinct registry ingredient
  names (75.6% of ingredient occurrences) were known to DDInter; the rest are mostly nutrients,
  infusions, biologics and newer molecules.
- The pair table stores names in byte order (`COLLATE "C"`) so the database and Python agree on
  which name comes first.

## Update 2026-12-06: disease synonyms from MONDO

A MeDIC contraindication row is shown only when its own label text names the condition in a
sentence that says the drug must not be used. MeDIC names a condition by its ontology name, and the
label often says it in other words ("narrow-angle glaucoma" for "angle-closure glaucoma", "cardiac
failure" for "heart failure"), so 3,530 of 7,214 rows were hidden for that reason alone (evaluation
2026-12-03, root cause E). The check now reads the label with the condition's name and each of its
exact synonyms from MONDO (Monarch Initiative, CC BY 4.0), found by the MONDO id MeDIC gives; the
row keeps MeDIC's name. RELATED and NARROW synonyms name other conditions and abbreviations are
found inside other words, so neither is used. The sentence rules are unchanged.

- `interactions-extract-mondo` writes the exact synonyms of MeDIC's diseases from the OBO file
  (53 MB, kept on the machine) to `data/interactions/mondo/synonyms.tsv` (1,872 synonyms of 453
  of MeDIC's 776 diseases, 79 KB, committed).
- Migration `interactions_0003` adds `interactions.disease_synonym` and loads that table, so the
  production database gets it with the migration; `interactions-load-mondo` reloads a newer one.
- Rows shown, of the 7,214 recorded for one-ingredient products: 1,169 → 1,505 (16% → 21%);
  products shown at least one: 709 → 782 of 2,082.

What it does not change: MeDIC knows 404 of the registry's 1,674 ingredient names, so 3,998 of
9,265 products have an ingredient it knows (3,263 have all of them). The rest have no
contraindication rows from any source, and the tool says so instead of "none".

## Update 2026-12-06: US label mentions for ingredients DDInter lacks

DDInter has no record for 695 of the registry's ingredient names (dabigatran, candesartan and
others), so any pair with one of them was only "not covered". The check takes an optional
`LabelSections` port: for such a pair it reads the drug-interactions section of each ingredient's
US label, stored as chunks by the knowledge context, and a section that names the other
ingredient gives a `label_mention` finding: no severity (a label states, it does not grade), the
sentence as written and the DailyMed page. The port is implemented in `bootstrap/label_sections.py`
over the knowledge context's stored chunks, so neither context imports the other. Rules of what
counts are in `domain/label_mentions.py` (whole words; no "no interaction" or "no dose change"
sentences; not a name used as a measure or a drug class; not a solvent). Measured: 453 ingredient
pairs, 96 of the 695 ingredients covered by at least one.

## Update 2026-12-06: label mentions reviewed, fixed and judged by a language model

A random sample of 50 mentions was read by hand: 37 right, 12 wrong, 1 unclear. The wrong ones had
four causes, and the first three are fixed with rules that know no medicine:

1. A sentence cut where two stored label pieces meet (they overlap by up to 200 characters): the
   pieces of a section are joined, overlap removed, before sentences are read.
2. Other wordings of "no change": "No dosage adjustment needed", "is recommended", "did not
   reveal any pharmacokinetic interaction".
3. A name that is part of another term: "calcium free phosphate binders", "phosphate-binding",
   "phosphate transport", "alanine transaminase", "radioactive iodine uptake", and a salt word
   right after another drug's name ("FLUDARABINE PHOSPHATE"). Also skipped: a pair where one
   ingredient name contains the other (the mycophenolate label naming "mycophenolate mofetil").

The fourth needs the sentence's meaning ("can be started after discontinuation of glatiramer", a
test result, an example given for other drugs). `interactions-judge-mentions` asks the assistant's
language model (gpt-oss-120b on Groq, temperature 0) one question per sentence: does it describe the
two used together, `yes`, `no` or `unclear`. The answers are committed
(`data/interactions/label-mentions/verdicts.tsv`), loaded by migration interactions_0004 and by
`interactions-load-verdicts`, and the check hides a sentence answered `no`, matched by a fingerprint
of the sentence, so a changed label is shown until it is judged again. The model never writes what
the user reads; it can only hide a label sentence. Rejected: embeddings, which measure how alike two
texts are, not whether a sentence says two drugs act together; and asking the model at request time
(about a second a call, shared rate limit with the assistant).

State on 2026-12-06. The registry has 375 such sentences. A run over all of them took over two
hours on the free plan's rate limit and was stopped at 300 without saving (the command now saves
after every answer and can run in parts with `--limit`). The table holds the model's answers from
the two samples read by hand: 79 sentences the check still quotes (66 `yes`, 9 `no`, 4
`unclear`). The other sentences are shown as the rules find them.

The second sample of 50, with the hand review and the model's answers, is a unit test
(`tests/unit/interactions/reviewed_label_mentions.tsv`), so no model is called to check a change:

| | right shown | right hidden | wrong shown | wrong hidden |
|---|---|---|---|---|
| rules alone | 41 | 0 | 3 | 6 |
| rules and the model's answers | 40 | 1 | 0 | 9 |

Three of its wrong sentences led to rules ("no effect on", a laboratory test, "calcium ions"), so
for the rules it is no longer an unseen sample. The model hid one right sentence: the lidocaine
label lists benzocaine among drugs that add to the risk of methemoglobinemia.

The registry also spells 15 ingredients in ways DDInter does not know (CIPROFLOXACINE, DROSPINENONE
in YASMIN, FORMTEROL in SYMBICORT); they are aliases now, so those pairs get DDInter's graded answer.
A label stored under the registry's own spelling is still found. PIRFENOXONE (CATALIN eye drops) is
pirenoxine, not pirfenidone, and is not aliased.
