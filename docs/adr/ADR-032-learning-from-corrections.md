# ADR-032: a misread name offers what people picked for it before

Status: accepted, 2026-12-24 (Phase 4 plan, wave C, approved by the owner).

## Context

The model that reads a photo misreads some names the same way each time. The person already picks the right product
on the review screen, and that answer was lost.

## Decision

1. **Asked once, off until then.** After the first correction the app asks. The answer is in the account screen.
   A no deletes everything kept from that person, and so does deleting the account.
2. **Only the misread word and the brand are kept** (`recognition.corrections`), one brand a person and word, under row-level
   security: no photo, no other line, no strength, no register number.
3. **A word is kept only when at most one letter in three differs from the brand chosen.** A name of a person on a prescription
   must not get in. Measured on 2026-12-24: of 11 full names tried, none is that near to any of 8,897 registered brands
   (at 0.4 two are); of 60 single first names, 16 are near some brand, but the person must also have picked that brand for it.
   On 64 readings of our labelled photos that differ from the label, 21 are within the limit; most of the rest are
   another product altogether.
4. **It offers, it never decides.** The person's own correction is offered to them at the next scan, others' only after three
   accounts made the same one. The products are searched in the registry again with the strength and form read now, and carry a
   note. The confidence of the line does not change. On a line that was sure, the products are added at the end and the
   person chooses.
5. What counts as a correction: confirming a line of a prescription, or linking a barcode, with another product than the
   first one offered. Opening a product to read about it does not count.
6. A failure to read the corrections never stops a scan. `PHARMAVIQUE_FEATURE_CORRECTIONS=false` switches it all off.

## Consequences

- Misreadings further from the name than one letter in three are not learned.
- Three accounts of one person could make a wrong brand appear in the list, with its note, for a name spelled like it.
- It helps from the second scan of the same misreading. How often that happens is not measured: it needs real use.
