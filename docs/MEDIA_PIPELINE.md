# Product pictures

Status 2026-12-22: the pictures collected until 2026-12-17 stay, and **no new ones are collected**. The
code that read shop pages, sitemaps and search results was removed on the owner's request
([ADR-029](adr/ADR-029-weekly-refresh-and-removals.md)); it is in the git history before that date.

## What a drug shows

Each drug has one row in `data/media/mapping.jsonl`:

- `picture_kind = real`: a stored picture, with its source page and trust `unofficial_unverified`.
  `picture_check` says how it was checked: `confirmed`, `likely` or `not_confirmed` (the text on the
  box), or that it is another strength or variant: `strength_conflict`, `page_conflict`, `same_brand`.
  Those three are given only with `?close=true`, and the app labels them as approximate
  ([ADR-030](adr/ADR-030-every-stored-picture.md)). `wrong_product` is set by hand and never shown.
- `picture_kind = generated`: a plain picture of the dosage form. It is marked, never counted as a
  picture of the drug and never shown as its box. A new drug gets one of these.

## Commands

```bash
uv run pharmavique sfda-images-export --run-id <crawl run>   # the drugs of a crawl
uv run pharmavique sfda-images-map                           # write the mapping and its summary
uv run pharmavique sfda-images-report                        # coverage and the missing list
uv run pharmavique sfda-pictures-load                        # load the mapping into the catalog
```

## Files (under `data/media/`)

`images/` (not in git) holds the files, `images.jsonl` where each came from, `verification.jsonl` the text
read on each, `products.jsonl` the drugs, `mapping.jsonl` the result, `placeholders/` the stand-ins.

## Pictures on Vercel (Neon object storage), 2026-11-23

Vercel has no media folder. The pictures that belong to a drug (the mapping's `real` rows) are in the
public bucket `pharmavique` of the Neon project, under the same key the API uses
(`products/SA/<register>/<file>`). `scripts/upload_pictures_to_bucket.py` uploads them (safe to repeat;
the S3 settings come from the git-ignored `.env.neon-storage`); a picture without a drug is never
uploaded. When `PHARMAVIQUE_PICTURE_BASE_URL` is set (the bucket's public address,
`https://<branch>.storage.<region>.aws.neon.tech/pharmavique`), `GET /v1/products/{rn}/picture`
answers with a redirect to it; without it the API reads the media folder as before.
