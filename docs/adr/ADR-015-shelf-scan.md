# ADR-015: the pharmacist's shelf scan

Status: accepted, 2026-11-21. It shipped behind a flag that was off; **on 2026-11-22 the flag was
turned on by default** after the pipeline was run for real on generated pictures (owner asked for it
to be finished; Q-12 answered: use the vision model already configured for the box scan; Q-32 still
open: no real shelf photos exist yet). `PHARMAVIQUE_SHELF_SCAN_ENABLED=false` switches it off.

## Context

The box scan reads one box and the prescription scan reads a list. A pharmacist also wants to point the
phone at a shelf and get the medicines on it. Reading many boxes in one photo is harder than reading
one, and nobody has measured how well the configured vision models do it on real shelves: there are
no shelf photos to measure with.

## Decision

- **A third scan kind, `shelf`, on the same endpoint** (`POST /v1/recognition/scan?kind=shelf`, and the
  background job endpoint): the same vision readers, a different prompt ("list every box whose name you
  can read; do not count units, do not identify a box by colour or shape, do not read prices"), the
  same candidate matching against the registry, up to 40 lines, and one line per distinct name and
  strength (the same box seen twice is one line). Every line needs review, its match score is always
  shown, and no dose is ever read.
- **A flag** (`PHARMAVIQUE_SHELF_SCAN_ENABLED`, on by default since 2026-11-22; `GET /v1/features` tells
  the app). When off the endpoint answers 404 for `kind=shelf`; the box and prescription scans are
  unaffected.
- **Pharmacists only**: a signed-in pharmacist (or the operator) is needed, otherwise 401 or 403.
- **Nothing is added automatically.** The app shows each proposed box with up to three registry
  candidates and their scores; the pharmacist ticks the right one and confirms. Only confirmed medicines
  join the **shelf list** (`POST /v1/me/shelf`, at most 100 at a time, unknown register numbers are
  refused and reported).
- **The shelf list** (`watchlist.shelf_items`, migration `watchlist_0003`) is per pharmacist, under the
  same forced row-level security as the other personal tables, deleted with the account, at most 2,000
  medicines. It says which medicines the pharmacist shelves; **it holds no counts and says nothing
  about stock.** A medicine on the shelf list raises the same alerts as a saved one (a price change,
  a withdrawal), because the alert handler's holder lookup includes it.
- The photo is read in memory and dropped; nothing about a shelf is stored but the confirmed list.

## Measured on 2026-11-22 (generated pictures only)

`scripts/scan_eval.py` drew shelves of eight clean printed boxes from real registry names and ran the
real vision models: 32 of 32 names read, no invented lines, the right brand first for 32 of 32 and the
exact register number first for 21 of 32 (66%; a brand often has several register numbers, so the
pharmacist's confirmation picks the product), about 12 seconds a picture. **This is an upper bound**:
clean text on flat colour, no glare, angle, clutter or handwriting. See
[SCAN_EVALUATION.md](../SCAN_EVALUATION.md).

## Consequences

- Until real photos exist the accuracy on real shelves is unknown. The first thing to do is to run a
  set of real shelf photos, label them, and measure how many boxes are read, how many are
  matched to the right register number and how many are missed (Q-32); thresholds and the 40-line cap
  are guesses until then.
- Names that look alike (LASA) matter more on a shelf than anywhere: the screen shows the score, but
  the scan does not yet lower its confidence for confusable names.
- Not built: counts, expiry dates, a per-pharmacy tenant list shared by several pharmacists (the list
  is per account), and a shelf photo history.

## Amendment, 2026-12-23: alerts on the shelf screen

`GET /v1/me/shelf/alerts` lists the shelf medicines that have something recorded about them now: a
shortage or a withdrawal, and an SFDA notice or a price change in the chosen number of days (90 by
default). It is read from the catalog when the screen opens, so it also covers what was recorded before the
medicine joined the shelf. A notice says whether it is about the product or only its ingredient, and the
answer says that no alert does not mean the medicine is available.

## Amendment, 2026-12-24: one shelf from close, names only, two readers

Real photos exist now: 21 pictures of one shelf from close, with the names readable (numbers in
[SCAN_EVALUATION.md](../SCAN_EVALUATION.md)). With the code of before, the first six could not be used: five ended
in an error and the sixth gave four uncertain lines. What changed:

- **The person is told how to take the photo**: one shelf, from close, with the names clear. A photo of a
  whole pharmacy cannot be read by a person either.
- **A shelf has its own instruction: only the name on each box, with its strength.** Asked to copy all the
  text, the reader wrote every word on forty boxes and ran out of its 20 seconds.
- **Two models read the photo at the same time** (Llama 4 Scout and Mistral Small 3.1, 30 seconds each) and
  their lists are joined. A name only one of them wrote is listed as `uncertain`.
- **No language model decides what a shelf name is.** The identifier renamed boxes to other medicines
  ([ADR-025](ADR-025-ai-audit-2026-12.md), amendment of the same day), so each name is looked up as written.
- **A model that repeats itself is stopped.** Mistral wrote one name until its limit on 5 of the 21
  pictures. A frequency penalty of 0.5 ended that on all five; an answer is at most 500 tokens, and one that
  still loops or is cut at the limit counts as a failed reading, never as a list.
- Every suggestion shows its ingredients, strength and form, because many products share a name.
