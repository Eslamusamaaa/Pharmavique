# Measuring the scans (box, prescription, shelf)

Date: 2026-11-22. Tool: `scripts/scan_eval.py`. The scans call a vision model through OpenRouter and then
match what it read against the registry. This page says what was measured, what it does not show, and
how to measure real photos (Q-32).

## What was measured (generated pictures, the real models)

The tool drew pictures from real registry names and ran the same use case the API runs, with the models
in `PHARMAVIQUE_VISION_MODELS`. The text is clean and printed, so **these numbers are an upper bound**.

| Scan | Pictures | Medicines | Name read | Same brand first | Exact product first | Invented lines | Seconds per picture |
|---|---|---|---|---|---|---|---|
| Box | 4 | 4 | 4 (100%) | 4 (100%) | 3 (75%) | 0 | 6 (median) |
| Prescription | 3 | 12 | 12 (100%) | 12 (100%) | 10 (83%) | 0 | 18 (median) |
| Shelf | 4 | 32 | 32 (100%) | 32 (100%) | 21 (66%) | 0 | 12 (median), 22 at most |

- On prescriptions the dose was **not read in any line** (0 of 12), as the rule requires.
- "Exact product first" is lower than "same brand first" because one brand often has several register
  numbers (strengths, pack sizes). The person confirms the exact product after the scan.
- Not covered by these numbers: glare, angles, blur, crowded shelves, boxes whose name is partly hidden,
  Arabic-only boxes, handwritten prescriptions, photos taken in a pharmacy. They are the real risk.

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
"هيدروكسي يوريا". These thumbnails are smaller than any phone photo; photos taken in a pharmacy are
still not measured, and they are what decides whether the reader is good enough.

The picture of TRACTOCILE `0809222595` (the concentrate's box) and the 1 g CLAVODAR box filed under
the 625 mg tablets `0801256563` and the suspension `1904269456` are marked `wrong_product` in
`data/media/verification.jsonl` and the mapping, after looking at them: the API does not show them.

## Measure real photos (the dataset format)

Decision of 2026-11-25: the photos come from the internet and from pictures people posted (a patient, a
group), for boxes, prescriptions and shelves. They can show people, so **the photos stay on this machine
and never go to git**; only the answer file and the results do.

1. Put the photos in `data/eval/images/` (the folder is ignored by git).
2. Write the answers in the committed file `eval/scan/labels.csv`:

   ```
   file,kind,register_numbers,source_url,notes
   box-001.jpg,box,0902221712,https://example.org/where-it-was-found,dim light
   rx-001.jpg,prescription,0902221712;1802256914,,printed
   shelf-001.jpg,shelf,0902221712;0211234420;1802256914,,
   ```

   - `file`: the photo's name inside `data/eval/images/`; `kind`: `box`, `prescription` or `shelf`.
   - `register_numbers`: the medicines really visible or written (look them up in the app), `;` apart.
   - `source_url`: where the photo came from (empty when the owner took it); `notes`: light, angle, hand
     writing.
   - **No patient, doctor or any other person's name, phone or id**, not in the file and not in the
     notes. The tool refuses a file with a column named like one (`patient`, `name`, `doctor`, `phone`,
     `id`).
3. Run it for one kind at a time and keep the result:

   ```powershell
   uv run python scripts/scan_eval.py --kind box --labels eval/scan/labels.csv --report eval/scan/result-box.json --labelled-by "the owner"
   ```

   It prints, per picture and in total: names read, the right product first and in the first three
   (recall at 1 and at 3), the same brand first and in the first three, lines the model invented,
   seconds per picture and, for prescriptions, that no dose was read. It then prints the **failure
   cases**: `name_not_read` (a medicine on the label that no line named), `wrong_product` (the name was
   read but the right product was not first; with the three it offered) and `extra_line` (a line that
   matches no labelled medicine, with whether it was called confident).
4. `--report` writes a JSON with the numbers, the cases and the confidence table, and nothing else (no
   image, no text that was read). Commit it and record the date, the number of photos and who
   labelled them below.

The older layout (`--folder` with a `labels.csv` next to the photos) still works.

### Not sure of the name: ask, do not guess

Each scanned line now says `confidence`: `confident` when the registry name that matches best scores at
least `PHARMAVIQUE_SCAN_MIN_SCORE` (default 0.9), otherwise `uncertain` (and always when no name matched).
A person confirms every line either way and no medical information appears before they do. For an
uncertain line the app says it is not sure, offers the three closest names, a "none of these" search by
name and a button to retake the photo.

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
