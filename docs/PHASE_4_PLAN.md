# Phase 4 plan: barcode, learning from corrections, family, expiry reminders, a page for the doctor

Date: 2026-12-24. The owner asked for all five and approved this plan on 2026-12-24. Facts about the
code were checked that day; what is still to be proven is marked "to check".

## 1. What was found

| Point | Finding |
|---|---|
| Codes on Saudi boxes | SFDA's track and trace system reads a GS1 DataMatrix with GTIN, serial number, expiry date and batch ([integration guide 2.1](https://sfda.gov.sa/sites/default/files/2024-08/IntegrationGuideDTTSV21.pdf)) |
| GTIN to registration number | **No public source found.** None of our 9,291 products holds a barcode, and the one page of SFDA's public drugs reference list that was opened shows warehouse, names and registration number only. SFDA's stakeholder portal knows GTINs, but it is for registered companies |
| Reading the code | `expo-camera` already lists `datamatrix`, and its web build falls back to `barcode-detector` (`zxing-wasm`), both installed. No new package. To check: iPhone Safari, small codes, and where the wasm file is loaded from |
| Saved medicines | `watchlist.saved_medicines` and `allergies` are keyed by the account alone: one person per account |
| Emails | Sent by the weekly refresh, so a reminder can be up to a week off its date |
| PDF | No library and no print view. The browser's own "print / save as PDF" is enough |

## 2. Order

| Wave | Item | Why here |
|---|---|---|
| A | Barcode (built 2026-12-24, ADR-031) | Uses no model quota. The expiry date feeds wave B |
| B | Expiry and buy-again reminders (built 2026-12-24) | Uses A's date, works with a typed one too |
| C | Learning from corrections (built 2026-12-24, ADR-032) | Independent of the others |
| D | Family (built 2026-12-24, ADR-033) | Changes the keys of tables that B and E read; done before E |
| E | Page for the doctor (built 2026-12-24, ADR-034) | Needs D: one page per person |

The backup photo reader (already written, not committed) is decided separately, after the box test.
Each wave has its own feature flag, reversible migration, tests first, and its own push.

## 3. What each wave does

**A. Barcode.** The box camera also looks for the code. Parsing (GTIN check digit, expiry, batch) is pure domain
code. A known GTIN opens the product at once. An unknown one continues with the photo; when the person confirms the
product, the pair GTIN and registration number is stored. The serial number identifies one box, so it is never sent or
stored. A pair is `unofficial_unverified`: shown as "possible, check the box" until two different accounts confirmed
the same product, and never used when accounts disagree. If SFDA or a company gives an official list, it is imported and wins.

**B. Reminders.** Optional expiry date and buy-again date on a saved medicine. An email and an in-app alert
about 30 days and about 7 days before. It states the date only: nothing about doses or whether to keep taking it.
As built: `watchlist_0006`, `PATCH /v1/me/medicines/{n}/dates`, `pharmavique reminders`, flag `reminders`. The early
reminder is skipped for a date written less than 30 days ahead, and a past medicine raises none.

**C. Corrections.** When the person picks another product than the first offered, and has agreed, the
word read and the product chosen are kept: no photo, no other line. It only adds a candidate for the person to choose
and never makes a line sure. The person's own corrections help them at once; others only after three different accounts
made the same one. Words that could be a person's name are the risk, so only a word within a set spelling distance of the
chosen product's name is stored.
As built: `recognition_0002`, `/v1/recognition/corrections` and `/consent`, flag `corrections`. The brand is kept, not the
product, and at most one letter in three may differ. The review screen searches by name in place.

**D. Family.** Up to 8 people on one account, each with a label (such as "Mother"), medicines and allergies.
Existing data stays with the account holder. Interaction and allergy checks run within one person, never across.
Alerts say whose medicine it is. Deleting a person deletes their data; deleting the account deletes all.
Row-level security stays on the account.
As built: `watchlist_0007` and `0008` (applied one before and one after the deployment), `/v1/me/people`, `?person=`, flag
`family`, 8 people beside the account holder.

**E. Page for the doctor.** A print view of one person: current medicines, past ones, allergies, recorded interactions
with source and severity, date, and the disclaimer. Made on request and not stored; no public link.
As built: made in the browser from the answers the medicines screen uses; flag `doctor_page`; website only.

## 4. Assumptions, used unless the owner says otherwise

1. Two accounts confirm a barcode; three confirm a correction.
2. Corrections are off until the person agrees, with a switch in the account screen.
3. Reminders go by email and in the app (Q-18: no push).
4. The label of a family member is free text; the app suggests a relation, not a full name.

## 5. Done means

The checks in `CLAUDE.md`; an ADR for A, C and D; `docs/OPEN_QUESTIONS.md` with the official GTIN source as an open
question; the barcode tried on real boxes with a phone, which only the owner can do.
