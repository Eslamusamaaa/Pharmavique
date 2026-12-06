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
