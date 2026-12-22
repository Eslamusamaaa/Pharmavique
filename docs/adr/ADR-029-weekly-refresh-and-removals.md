# ADR-029: a weekly refresh, and the removal of pharmacies and background jobs

Status: accepted, 2026-12-22 (owner). Replaces [ADR-002](ADR-002-job-queue.md),
[ADR-013](ADR-013-pharmacy-finder-and-location.md) and [ADR-019](ADR-019-offers-context.md), and the
jobs part of [ADR-012](ADR-012-shared-state-read-cache-and-jobs.md).

## Context

- The daily refresh of SFDA data kept ending red or `partial`. One product (BRIDION) had no Arabic
  details page and was never asked for again, so no run counted as complete, and drugs that left
  SFDA's list were never withdrawn. The other failures were SFDA's site answering 5xx or not at all.
- The nearby-pharmacy finder, the online price comparison (`offers`) and the crawl of pharmacy sites
  for pictures were built, and the owner does not want them any more.
- `POST /v1/jobs/*`, their queue and the `worker` process existed for load that never came. The app
  never called them.

## Decision

1. **Weekly.** The refresh starts on Friday at 01:17 UTC. Saturday and Sunday are retry days: they run
   only when no complete refresh exists yet. The artifact `refresh-complete` is the only proof of a
   whole refresh, and a watchdog looks for it on Monday. Data is called overdue after ten days.
2. **Interruptions by the site are resumed**, up to three times with a wait: a lost connection, HTTP
   5xx, a page without its table, an unreachable robots.txt. A block (401, 403, 429, a robots.txt
   refusal) is never retried.
3. **Pages that were missing are asked for first** in the next run, so one gap cannot stay for ever.
4. **Pharmacies are removed**: the finder, its city points, the `offers` schema, and every crawler of
   pharmacy sites. Stored product pictures stay (owner's choice); no new ones are collected.
5. **Background jobs are removed**, with Arq. Scans and questions are answered in the request, which
   the app always did.
6. **Alerts cover shortages, recalls and safety notices.** Loading a list publishes
   `catalog.ProductNoticePublished` for a product that a row names for the first time. A notice with a
   date older than 90 days is not news, and more than 1,000 at once are held back, because an email
   cannot be recalled.

## Consequences

- A shortage or a price can be up to a week old. The app shows the date of each source.
- The first two complete runs withdraw about 122 drugs that left SFDA's list. The limit of one run is
  200 until 2027-01-15 and 60 after it (Q-40).
- `offers_0005` and `catalog_0007` delete data for good. Their downgrades recreate empty tables. They
  run **after** the code that no longer reads those tables is live.
- The migrations of `offers` moved to `migrations/retired/offers`, so an existing database can still
  walk its history.
