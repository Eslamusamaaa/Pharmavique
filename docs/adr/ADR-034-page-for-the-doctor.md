# ADR-034: a page to print for the doctor

Status: accepted, 2026-12-24 (Phase 4 plan, wave E, approved by the owner).

## Context

A doctor asks what a person takes. The answer is in the app, one screen at a time, on a phone.

## Decision

1. **The page is made in the browser** from the answers the medicines screen already uses (`/v1/me/medicines`, `/allergies`,
   `/history/interactions`). Nothing new is stored or sent, there is no public link, and it is gone when the screen is left.
   The browser prints it or saves it as a PDF.
2. **It holds one person's** current and past medicines, allergies, recorded interactions with the source and its severity, the
   date, and the disclaimer, with English beside the Arabic. The name is a line to fill in by hand: the app does not know it.
3. **It says what it does not know.** "None found", "not checked" (fewer than two medicines) and "could not be loaded" are
   three different sentences. `/history/interactions` now also names the ingredients the source cannot judge (`unmatched`) and
   the medicines left out (`not_compared`: beyond the 30 compared, or no longer in the registry).
4. **One row for two ingredients**, with every box that has them. A row for each two boxes made 11 pages out of 16 medicines;
   this makes 7.
5. It says that the account holder entered the list and that doses are not kept. It advises nothing.
6. `PHARMAVIQUE_FEATURE_DOCTOR_PAGE=false` hides it. It is on the website only, because printing is the browser's.

## Consequences

- A saved PDF is the person's own file: the app cannot take it back or bring it up to date, so the date is on it.
- Someone with many medicines gets a long table: recorded interactions of every severity are listed, none is hidden.
