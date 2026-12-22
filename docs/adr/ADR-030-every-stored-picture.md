# ADR-030: show every usable stored picture, and say when it is approximate

Status: accepted, 2026-12-22 (owner: "a drug we have a picture for must have a picture on the site").

## Context

5,420 drugs had a stored picture and the site showed 3,537. The other 1,883 were held back because the
box or its shop page named another strength or variant of the brand. At the same time some of the
pictures shown were not medicines at all: a shop's logo, a pack of nappies on PROF, sunglasses on
PROPOFOL. The check compared words, and a shop page can name a drug under any picture.

## Decision

1. **Every chosen picture whose box does not show the drug's name was looked at by eye** (616 files,
   2026-12-22), and so was each replacement, until none was left. A wrong one is `wrong_product` in
   `data/media/verification.jsonl` and is never used, by any drug.
2. **The mapping picks in this order**: the drug's own picture; the picture of another registration of
   the same product (same company, name, ingredients, strengths and form); a box of the brand in
   another strength, its own or another registration's (`same_brand`, same company, ingredients and
   form group). A generic name ("LIDOCAINE 5%") borrows nothing: every maker has another box.
3. **Another strength or variant is shown and labelled.** `GET /v1/products/{rn}/picture` still answers
   404 for it, so a client that does not know about it cannot show a wrong box as the right one.
   `?close=true` gives it, and the app then writes that the picture is approximate.
4. A strength in units (IU) on the shop page counts like one in mg.

## Consequences

- 5,504 drugs have a picture: 3,561 exact by the stored checks, the rest labelled in the app.
- 84 drugs have only wrong pictures stored and show the placeholder; 3,751 have no stored picture.
- The check of the remaining boxes is the text read on them. A box that names the brand and hides its
  strength can still be shown without the label.
