# ADR-031: a barcode names a product once people confirm it

Status: accepted, 2026-12-24 (Phase 4 plan, wave A, approved by the owner).

## Context

Boxes in Saudi Arabia carry a GS1 DataMatrix with the product number (GTIN), expiry date, batch and serial number.
Reading it needs no model and no quota. A GTIN is not SFDA's registration number, no product in our registry data has
one, and no public source that links the two was found (Q-49).

## Decision

1. **The code is read on the phone** (`mobile/src/scan/gs1.ts`). Only the GTIN is sent. The expiry date is shown and
   not sent; the batch and the serial number, which identify one box, are dropped there.
2. **People make the link.** A person who scans an unknown box photographs its name, picks the product, and the pair is kept in
   `recognition.barcode_confirmations`, one row a person and barcode, under row-level security. Deleting the account deletes it.
3. **One person is "possible, check the box"; two who agree are "confirmed"; people who disagree name no product.** Every
   answer says `unofficial_unverified`.
4. The website serves the reader's wasm file itself, so no third party sees the visitor. Browsers with their own
   reader use that.
5. `PHARMAVIQUE_FEATURE_BARCODE=false` switches it off; the app then keeps to the photo.

## Consequences

- At first most boxes are unknown. The expiry date is read from the first day.
- One wrong confirmation takes the name away from a barcode until that person corrects it or a list decides. That is
  the safe side, and it can be abused; if it is, disagreement needs a rule of its own.
- Several registrations of one same-looking product may split the confirmations.
- Tried in Chromium with a filmed code. Not tried yet: an iPhone, and real boxes with small codes.
