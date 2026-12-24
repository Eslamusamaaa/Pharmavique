# Measuring the scans (box, prescription, shelf)

First written on 2026-11-22, last measured on 2026-12-24. Tool: `scripts/scan_eval.py`. A scan reads the
photo with vision models (Cloudflare, then OpenRouter) and matches what they read against the
registry.
This page says what was measured, what it does not show, and how to measure more photos (Q-32).

## Real shelves and prescriptions (2026-12-24)

21 photos of **one shelf from close** whose names a person can read, and 36 prescriptions cut to their
medicine lines: 33 handwritten, 14 of them Egyptian. They come from the internet (`source_url` in
`eval/scan/labels.csv`; the pictures stay on the machine that measures) and were labelled by eye, **not by
a pharmacist**. Most of these medicines are not registered in Saudi Arabia, so their names can be read but
not matched: 15 registered products and 119 other names on the shelves, 13 and 63 on the prescriptions.

**Not finished.** The readers' free share ran out ([below](#what-a-scan-costs)). Still to be measured: 28 of
the 36 prescriptions, box photos with the new code, and the shelves once more with the final settings (most
were read while the limit on repeated words was still being chosen).

### Prescriptions: 8 of the 36, the same readings given to the old code and to the new

| | Before | Now |
|---|---|---|
| Pictures that failed (the reader took more than 20 s) | 2 | 0 |
| Names read, letter for letter | 8 of 23 | 11 of 23 |
| Registered product offered first | 2 of 4 | 3 of 4 |
| Lines called sure although no such name is on the paper | **5** | 0 |
| Products taken with one press | 10, **8 of them wrong** | 1, none wrong |
| Doses shown | 0 | 0 |

The old code replaced a name it did not know by the closest registered one and called it sure: Evastin
became AVASTIN (an infusion), Nicardia became INDICARDIN, Rantac became Pantrox. Now a name stays as it was
read and unsure, with the closest products and a search by name under it. Handwriting is still read badly:
about half of the names have a wrong letter, so the person's check is what makes the result right.

### Shelves: 21 pictures

| | Now |
|---|---|
| Pictures that failed | 0 |
| Names read, letter for letter | 96 of 134 (72%) |
| Registered product offered first | 13 of 15 |
| Lines whose name is not on the shelf (a misread one) | 38 of 194, **none called sure** |

With the code of before, seven of these pictures were tried: six ended in an error and the seventh gave
four unsure lines.

### A name read with its ingredient or its form

One shelf line, "Crestor Rosuvastatin 10 mg", offered CREVAST and Emiros and not CRESTOR: the ingredient
weighed more than the name. The name is now also searched without the words that the registry states of the
products found, and a registered name that is only longer by its form counts as read in full ("Nasonex" is
"NASONEX 0.05% NASAL SPRAY"). Measured on the registry itself, with 500 names picked at random and written
as a box prints them (no photo, so only the matching is measured):

| Written | | Before | Now |
|---|---|---|---|
| Name, ingredient and strength | right name first | 295 | 494 |
| | called sure | 61 | 421 |
| Name and form | right name first | 493 | 499 |
| | called sure | 443 | 498 |

No other name was called sure. About 1,000 of the 9,291 products lost the sure answer to their own form;
now about 180 do, most of them injections whose form the registry states as "Solution". On the 21 shelves
the two Crestor lines became right and none became worse.

A strength printed per ml is compared too: "Cefix 20 mg/ml" is "CEFIX 100MG-5ML SUSPENSION". Of the products
with one ingredient, 469 would have been called another strength with their own strength on the box; now 43.
It only confirms a product and never rules one out, because SFDA states some suspensions per ml by what is
in 5 ml ("200 mg/ml" for AUGMENTIN 228 MG-5ML).

### What a scan costs

A prescription or a shelf takes about 67 neurons of Cloudflare's free share (two readers; one took 37), so
10,000 neurons are about 150 scans, shared with the embeddings of the search. **The share is counted over
the last 24 hours**, although Cloudflare's pricing page says it returns at 00:00 UTC: on 2026-12-24 every
request was still refused (HTTP 429, code 4006) at 01:40 UTC, [others](https://github.com/cloudflare/cloudflare-docs/issues/34137)
measured about 24 hours after the last use, and [a correction of the page](https://github.com/cloudflare/cloudflare-docs/pull/36628)
is open. When it is used up, both Cloudflare readers refuse for hours.

Reading takes 9 s for a prescription (median; 28 s at most) and 6 s for a shelf (12 s at most).

## Generated pictures (2026-11-22)

The tool drew pictures from real registry names and ran the same use case the API runs, with the models
of that time (OpenRouter). The text is clean and printed, so **these numbers are an upper bound**.

| Scan | Pictures | Medicines | Name read | Same brand first | Exact product first | Invented lines | Seconds per picture |
|---|---|---|---|---|---|---|---|
| Box | 4 | 4 | 4 (100%) | 4 (100%) | 3 (75%) | 0 | 6 (median) |
| Prescription | 3 | 12 | 12 (100%) | 12 (100%) | 10 (83%) | 0 | 18 (median) |
| Shelf | 4 | 32 | 32 (100%) | 32 (100%) | 21 (66%) | 0 | 12 (median), 22 at most |

- On prescriptions the dose was **not read in any line** (0 of 12), as the rule requires.
- "Exact product first" is lower than "same brand first" because one brand often has several register
  numbers (strengths, pack sizes). The person confirms the exact product after the scan.
- Not covered by these numbers: glare, angles, blur, crowded shelves, boxes whose name is partly hidden,
  Arabic-only boxes, handwritten prescriptions, photos taken in a pharmacy. They are the real risk, and
  the real photos above show it.

### Pharmacy box photos and the strength fix (2026-12-06)

25 real pharmacy box pictures from `catalog.product_pictures` (kind `real`, status `matched`, verification
`confirmed`, so pictures whose text an earlier OCR already confirmed: a regression check, not a measure on
new photos), and 8 drawn prescriptions of 3 medicines. Same pictures before and after the change.

| Scan | Measure | Before | After |
|---|---|---|---|
| Box (25) | Name read | 21 (84%) | 22 (88%) |
| Box (25) | Exact product first | 17 (68%) | 18 (72%) |
| Box (25) | Exact product in the three offered | 20 (80%) | 21 (84%) |
| Prescription (24) | Exact product first | 17 (71%) | 19 (79%) |
| Prescription (24) | Doses read | 0 | 0 |

The name was read and the wrong strength of the brand came first, marked confident. Three causes, fixed in
`bootstrap/recognition_candidates.py`:

- **One shared number counted as the same strength.** "VIDONORM 5MG/8MG" matched "5MG/4MG" through the 5,
  "UNASYN 1000:500MG" matched "500:250MG" through the 500. Now a strength agrees only when a source states
  exactly what was read, or a combination's total ("Clavodar 1g" is 875 plus 125 mg); one holding the other
  counts a little; anything else is another strength, ranked down and marked.
- **The English and Arabic names were merged.** SFDA swapped the Arabic names of the two TAKEPRON capsules
  (the 15 mg one says "30 ملجم"), so both looked right. The Arabic name now counts only when neither the
  English name nor the ingredients state a strength.
- **Names without a strength** ("Remox", 250 mg and 500 mg) could not be told apart. Product cards now carry
  each ingredient's strength from the SFDA details page (`ProductCard.ingredients`), compared in mg.

What is left is not the matching: SFDA registers some products twice with the same strength and form
(SEFARIX 300 mg capsules `0904257214` and `2512223037`), two pictures are filed under the wrong product
(the TRACTOCILE picture of `0809222595` shows the concentrate for infusion; the CLAVODAR picture of
`1904269456` shows the 1 g tablets box), and three Arabic or partly hidden names were not read.

### Why the reader misses on these photos (2026-12-07)

The four misses that are the reader's, looked at one by one: every one is a shop thumbnail of about
265 x 265 pixels with only Arabic text and Arabic-Indic digits.

| Product | On the box | Read |
|---|---|---|
| BETAGEN `3003221897` | ١٦ ملجم | 10 ملجم |
| VOTREX 50 `2610222812` | فوتركس ٥٠ | the name without the 50 (two VOTREX products tie) |
| CUREAML `1406222189` | ٥٠٠ ملجم، ٣٠ كبسولة | the name without 500, and "قرص" for the capsules |
| AVODART `2306210821` | أفودارت ٠٫٥ ملجم | "0.5 ميلي": the unknown word drops the name's score from 0.95 to 0.58 |

The matching is not the cause: with what is printed ("AVODART 0.5 ملجم") the right product scores
0.95. Enlarging the pictures four times before reading did not help: VOTREX read its 50, but AVODART
came back as another name ("لوتسيفار"), called confident, and a line "هيدروزون" was named from
"هيدروكسي يوريا" (the language model changed the name; since 2026-12-24 it may not). These thumbnails are
smaller than any phone photo.

The picture of TRACTOCILE `0809222595` (the concentrate's box) and the 1 g CLAVODAR box filed under
the 625 mg tablets `0801256563` and the suspension `1904269456` are marked `wrong_product` in
`data/media/verification.jsonl` and the mapping, after looking at them: the API does not show them.

## Measure real photos (the dataset format)

Decision of 2026-11-25: the photos come from the internet and from pictures people posted (a patient, a
group), for boxes, prescriptions and shelves. They can show people, so **the photos stay on this machine
and never go to git**; only the answer file and the results do.

1. Take the photo a real user would take: one box, one prescription, or **one shelf from close with the
   names readable**. A photo of a whole pharmacy measures nothing: a person cannot read it either.
   Put the photos in a folder that git ignores (`data/test-pictures/` holds the present set,
   `data/eval/images/` is the default). Cut a prescription to its medicine lines first, so that no
   name of a person is saved or sent to a model.
2. Write the answers in the committed file `eval/scan/labels.csv`:

   ```
   file,kind,register_numbers,other_names,unsure_lines,source_url,notes
   box-001.jpg,box,0902221712,,,https://example.org/where-it-was-found,dim light
   rx-001.jpg,prescription,0902221712;1802256914|1802256915,Mobitil,1,,handwritten
   shelf-001.jpg,shelf,0902221712;0211234420,Lomis;Losanta,,,
   ```

   - `file`: the photo's path inside that folder; `kind`: `box`, `prescription` or `shelf`.
   - `register_numbers`: the registered medicines really visible or written (look them up in the app), `;`
     apart, with `|` between the numbers of one product that SFDA registered twice.
   - `other_names`: the names on the photo that are not registered in Saudi Arabia, `;` apart. Reading them
     is measured too; matching them is not possible.
   - `unsure_lines`: how many more lines the person who labelled it could see but not read for sure. As many
     uncertain extra lines are not counted as invented.
   - `source_url`: where the photo came from (empty when the owner took it); `notes`: light, angle, hand
     writing.
   - **No patient, doctor or any other person's name, phone or id**, not in the file and not in the
     notes. The tool refuses a file with a column named like one (`patient`, `name`, `doctor`, `phone`,
     `id`).
3. Run it for one kind at a time and keep the result:

   ```powershell
   uv run python scripts/scan_eval.py --kind box --labels eval/scan/labels.csv --images data/test-pictures --report eval/scan/result-box.json --labelled-by "the owner"
   ```

   It prints, per picture and in total: names read, the right product first and in the first three
   (recall at 1 and at 3), the same brand first and in the first three, the names that are not registered,
   lines the model invented, seconds per picture and, for prescriptions, that no dose was read and how
   many products one press takes (and how many of those are wrong: it must be 0). It then prints the
   **failure cases**: `name_not_read` (a medicine on the label that no line named), `wrong_product` (the
   name was read but the right product was not first; with the three it offered), `extra_line` (a line that
   matches no labelled medicine, with whether it was called confident) and `wrong_with_one_press`.
4. `--report` writes a JSON with the numbers, the cases and the confidence table, and nothing else (no
   image, no text that was read). Commit it and record the date, the number of photos and who
   labelled them below.

The older layout (`--folder` with a `labels.csv` next to the photos) still works.

### Not sure of the name: ask, do not guess

Each scanned line says `confidence`: `confident` when a registered product was found by the name that was
read, with the same strength and form where they were read, and scores at least
`PHARMAVIQUE_SCAN_MIN_SCORE` (default 0.9). On a prescription and a shelf both readers must also have
written the name. Everything else is `uncertain`. A person confirms every line either way and no medical
information appears before they do. For an uncertain line the app says it is not sure, offers the three
closest products, a search by name and a button to retake the photo.

A sure name is not yet a sure product: "Augmentin" is nine registered products. `one_match` says whether
what was read leaves one product. Only then does confirming the line take it; otherwise every product of
that name is offered (up to ten), with its ingredients, strength and form, and the person picks.

**The 0.9 is a first value, not a measured one.** It comes from typed names (2026-11-25): a name printed
exactly scores 0.95 or more, one wrong letter about 0.7, an unrelated word 0.57 at most. Photos will
score differently. The last table the tool prints, for thresholds from 0.50 to 0.95, shows how many read
lines would count as confident and how many of those had the right product first, and how many right
ones would be asked about for nothing: choose the threshold from it once there are real photos.

## What to do with the result

- Names read below about 90% on real shelves: tell the owner; the shelf scan stays usable only as a
  helper (every box is confirmed anyway) and the limit of 40 boxes and the prompt are the first things to tune.
- Invented lines: they are the dangerous failure (a name nobody printed). Raise it before anything else.
- Exact product first low but same brand first high: improve the matching with the strength read from
  the box (the search currently ranks by name).
