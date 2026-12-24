# The weekly SFDA refresh on GitHub Actions

`.github/workflows/weekly-refresh.yml` runs `scripts/weekly_refresh.sh` and writes to the production
database. It cannot run on Vercel (it needs Chromium and up to three hours). Weekly since 2026-12-22
([ADR-029](adr/ADR-029-weekly-refresh-and-removals.md)); before that it ran every night.

## When it runs

| When (UTC) | What |
|---|---|
| Friday 01:17 | the refresh |
| Saturday and Sunday 01:17 | the same refresh, only when none has been complete since Friday |
| Monday 12:17 | `refresh-watchdog.yml`: red, with a mail, when no refresh was complete in 120 hours |

By hand: Actions, Weekly refresh, Run workflow. A short trial: steps `lists`, lists `drug-shortage`.

"Complete" means the artifact `refresh-complete` exists. It is written only when every step passed and
every drug and list was read; a run can be green without it, because SFDA did not answer for some pages.

## What it does

1. `sfda-update` against the last run (or the committed baseline `full-20261116`). Drugs whose details
   page was missing before are asked for first; when a page is still missing the update runs once more.
2. `sfda-load` (every drug), `sfda-withdraw-absent`, `search-reindex`, look-alike names, then
   `outbox-relay` and `notify-emails`, `analytics-rebuild` and `cache-invalidate`.
3. The fast lists (`sfda-lists --quick`): shortages, resolved shortages, safety alerts, labeling updates,
   circulars, DHPC letters, RMM, approvals. The run in the first seven days of a month also reads the drug
   companies. The detail pages of shortages and circulars are read before the load, because only they name
   the product. A list is loaded only with at least 85% of the baseline's rows; rows that state
   nothing but a name are not counted.
4. New shortages, recalls and safety notices become alerts (`alerts-relay-lists`, `alerts-email-lists`).
5. New rows of the knowledge lists get their documents read, and their chunks added and embedded.
6. `reminders` makes the alerts for the expiry and buy-again dates people wrote for their own boxes, and
   `notify-emails` runs once more. This happens even when a crawl or a load failed: it needs neither.

**The quick check** (`sfda_web/list_quick_check.py`). A full crawl of a list reads every page several times,
because the site's order is unstable: about an hour a day, while the eight fast lists gained one row
between 17 and 23 November 2026. With `--quick` the crawler first reads two pages, the first and the last.
When the total they give equals the last complete run's and every row on both pages is already known, the
list has not changed: that run's rows are written as today's (`mode: quick_check_unchanged`, `reused_from`
in the manifest) and the crawl is skipped. A new row, an edited row (a row's key includes a hash of its
cells) or a removed row changes the total or those pages. New rows appear on the first page (the RMM row of
2026-11-23 was on page 0). What it cannot see is an edit in the middle with the same total, so a full crawl
still runs when the last one is a week old (`full_crawl_at` in the manifest), when there is no earlier
complete run, and whenever a page looks odd. Tried for real on 2026-11-24: DHPC unchanged after 2 requests,
105 rows reused, 37 seconds.

## What happens when SFDA's site misbehaves

- Lost connection, HTTP 5xx, a page without its table, an unreachable robots.txt: the same crawl is resumed
  up to three times, with a longer wait each time. Lists are resumed the same way.
- A block (401, 403, 429) or a robots.txt refusal stops the crawl. It is never retried or worked around.
- What was read is kept in the artifact `refresh-state` for 60 days, so the next run goes on from it.

## Safeguards

- Refreshes, migrations and the picture load never overlap (concurrency group `data-refresh`).
- Before the drugs are read, the `catalog`, `search` and `interactions` schemas are copied and kept 14 days
  (`database-before-refresh`). They hold public registry data only: this repository is public, so accounts
  never go into an artifact. **Accounts backup** copies those to a second database.
- Nothing is withdrawn after a partial run, nor more than 60 drugs at once (200 until 2027-01-15, for the
  drugs that left the list while no run was complete).
- No alert is sent after a load that did not finish, for a row dated more than 90 days ago, or when one list
  brings more than 1,000 new notices.
- A failing step does not stop the next one, but the run ends red. Logs print counts only.
- Secrets are given only to the steps that use them.

**Restoring.** Download the artifact and load it with `pg_restore --data-only --single-transaction` after
emptying the tables, or ask for a branch restore in Neon.

**Repository secrets** (Settings, Secrets and variables, Actions): `NEON_DIRECT_URL` (the direct, not the
pooled, address), `PHARMAVIQUE_JWT_SECRET` (the same value as on Vercel: it signs the unsubscribe links),
`PHARMAVIQUE_OPENROUTER_API_KEY`, `PHARMAVIQUE_CLOUDFLARE_API_TOKEN`, `PHARMAVIQUE_CLOUDFLARE_ACCOUNT_ID`,
`PHARMAVIQUE_EMAIL_BACKEND`, `PHARMAVIQUE_EMAIL_FROM`, `PHARMAVIQUE_SMTP_HOST`, `PHARMAVIQUE_SMTP_PORT`,
`PHARMAVIQUE_SMTP_USERNAME`, `PHARMAVIQUE_SMTP_PASSWORD`. Optional: `PHARMAVIQUE_ALERT_EMAIL` (where failures
are mailed), `PHARMAVIQUE_REDIS_URL` (the shared cache), `PHARMAVIQUE_BACKUP_DATABASE_URL` (accounts backup),
`PHARMAVIQUE_GROQ_API_KEY` and `PHARMAVIQUE_ELEVENLABS_API_KEY` (AI check).

Each run writes `summary.md`, `ATTENTION.md` (what was not checked) and `events.jsonl` (one line per step)
under `data/refresh/<date>`, kept in the artifact `refresh-logs`.

## Neon transfer (2026-11-26)

Neon's free plan allows 5 GB of public network transfer a month (data that leaves the database).
By 2026-11-26 the project had used 4.2 GB, almost all of it from this workflow:

- **The copy before every run** dumped four schemas, `knowledge` included (about 50 MB compressed,
  much more on the wire), before both daily runs and every manual one. It now runs only before the
  run that loads drugs and leaves out `knowledge`, whose refresh only adds rows.
- **The drug load read every stored drug back** (9,213) to compare, although a few dozen had
  changed (`unchanged=9158` in the log). It now loads only the drugs whose record differs from the
  run last loaded (`sfda-load --changed-since`, compared between two local files), and everything
  on Fridays to repair any drift. `data/sfda/loaded.json` remembers the last loaded run.

The duplicate report of the migrate workflow (2026-11-25) found no extra copies in any table: the
refresh replaces rows, it does not append them.

## The failed runs of the daily refresh (diagnosed 2026-12-11)

Read from each run's `refresh-logs` artifact and step log with `gh` (the 2026-11-22 artifact had
expired, so its summary table was read from the step log). The four do not share a cause; three
were SFDA being unreachable or unstable, one was the script's own exit handling.

| run | step that failed | cause | status |
|---|---|---|---|
| 45081919886 (2026-11-22, by hand) | none in the table: `drugs-update` exit 2 | the script then counted a partial crawl (exit 2) as a failure | fixed 2026-11-23 (`5eaaa0d8`) |
| 46244511100 (2026-11-29) | `drugs-load` exit 5 | `--changed-since` left 2 drugs to load, one had no scientific name: 1 of 2 read as "50% missing, SFDA changed its pages" and the load was refused; the alerts were still sent after it | the label check now reads the whole run; alerts now wait for a whole load |
| 47248471868 (2026-12-04) | `drugs-update` exit 1, `lists-crawl` exit 1 | SFDA's robots.txt timed out through all four tries (`httpx.ConnectTimeout`); the exception escaped as a traceback, so the script never resumed | fixed 2026-12-11: an unreachable robots.txt is a resumable stop (exit 3) and the script resumes it |
| 48825523709 (2026-12-11) | `drugs-update` exit 3 after 21 min | SFDA answered HTTP 500 on pages 72 and 144, then served page 430 of 460 without its table three times; the crawl stopped and nothing was loaded | fixed 2026-12-11: the script resumes that stop the same way as a lost connection |

Classification: dropped connection (12-04), source instability (12-11), the script's own exit
handling (11-22), a load safeguard misfiring on a tiny sample (11-29). None was a block by the site.
The `lists-crawl` of 2026-12-04 died on the same robots.txt timeout and is not resumed; the noon run
reads the shortage lists again.

## A failed run

A failed step now names itself: one `::error` annotation per step (`weekly refresh: <step>`), the
cause-shaped lines of its log in the job summary (database addresses masked; `REFRESH_DIAGNOSE=0`
turns that off), and a `## Failed steps` line at the end. An unknown or empty `STEPS` is refused with
exit 2 instead of a green run that did nothing, and a lists run where no list was loadable is a
failure. After a load that did not finish, the alerts are not sent (`skipped` in the summary,
explained in `ATTENTION.md`).

| What the annotation names | What it means | Dispatch with |
|---|---|---|
| `drugs-update` | the crawl stopped (blocked, or still unreachable after three resumes) or SFDA's pages changed; nothing was loaded | `steps=drugs` |
| `drugs-load` | the crawl was fine and the load into Neon failed; the catalog may hold part of today, no alerts were sent | `steps=drugs`, then check `/ready` |
| `search-reindex`, `similar-names` | the catalog has today's rows, the read side does not | `steps=names` (no crawl) |
| `alerts-relay`, `alerts-email` | the load is in and the notifications are not | `steps=drugs` |
| `reminders`, `reminders-email` | people were not reminded of their own dates; the next run makes up for it if the date has not passed | `steps=drugs` or `steps=lists` |
| `lists-crawl`, `lists-load` | the list queue stopped, or no list had enough rows to load | `steps=lists` |
| `knowledge-*` | the documents, chunks or embeddings of the new knowledge rows | `steps=lists` with `fast_lists=dhpc,safety-alert,drugs-circulars,rmm,safety-labeling` |
| `STEPS` | a typo in the steps input | the right steps |
| the secret guard step | a secret is missing or empty | add the secret, then the same inputs |
| "stopped at its time limit" on one step | it ran longer than `STEP_LIMIT` (180 minutes) and was stopped; the next steps still ran | the step's own row above |
| the step `Refresh` timed out | the whole refresh took more than 240 minutes | `steps=lists`, then `steps=drugs` |

Every one is safe to repeat: the run id is `update-<date>` or `lists-<date>` in UTC, so a re-run on
the same UTC day resumes the same run from the cache, and `sfda-load` takes only what changed since
the run last loaded. The app's refresh page accepts the same exit codes as the script
(`OK_EXIT_CODES` in `analytics/domain/refresh.py`).
