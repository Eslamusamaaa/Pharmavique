# Running the daily SFDA refresh on GitHub Actions

Status 2026-11-22: **built** (`.github/workflows/daily-refresh.yml`, `scripts/daily_refresh.sh`); it runs once the repository secrets below are set. The refresh cannot run on Vercel or Neon (it needs
Chromium and about two hours; a Vercel function stops after 300 s and Vercel Cron on the Hobby plan
runs once a day at most). Today it runs only as the Windows task `PharmaviqueDailyRefresh` on the
owner's laptop and writes to the **local** database, so the Neon database is not refreshed.

## What was measured

- From a GitHub-hosted runner (Ubuntu, United States, Microsoft Azure) the SFDA site answered
  `robots.txt` and `/en/drugs-list` with HTTP 200 (4 to 6 s per request).
- Our own crawler (`pharmavique sfda-update --baseline full-20261116`) ran there for 4 minutes and read
  list pages 0 to 120 of 459 without a block, about 1.8 s a page. The whole list is about 14 minutes.
  Workflow: `.github/workflows/sfda-probe.yml` (manual, writes nothing anywhere).
- The laptop's own history: 2026-11-21 the drug update stopped after 21 minutes (exit 3, `aborted`);
  2026-11-22 it finished `partial` after 80 minutes and the lists crawl took 50 minutes (exit 2).
  So a full daily refresh is about two hours and the laptop's connection makes it unreliable.
- The repository is public, so GitHub-hosted minutes are free. A job may run 6 hours.

## How it runs

`.github/workflows/daily-refresh.yml` runs every day at 01:17 UTC (04:17 in Saudi Arabia; off the hour, when GitHub delays or drops fewer scheduled runs) and by hand
(Actions, Daily refresh, Run workflow; a short trial: steps `lists`, lists `drug-shortage`). It calls
`scripts/daily_refresh.sh`, the Linux twin of `scripts/daily_refresh.ps1`:

1. `sfda-update` against the last complete run (or the committed baseline `full-20261116`), then
   `sfda-load`, `sfda-withdraw-absent`, `search-reindex`, `outbox-relay`, `notify-emails`,
   `analytics-rebuild` and `cache-invalidate`.
2. The fast lists (`sfda-lists --quick`), loaded only when a list has at least 85% of the baseline's rows;
   the new rows of the knowledge lists get their documents read and their chunks added and embedded.

**How often each list is read** (owner's decision 2026-11-24):

| When | What |
|---|---|
| every day, 01:17 UTC | the drugs and the fast lists: shortage, resolved shortage, safety alerts, labeling updates, circulars, DHPC letters, RMM, approvals |
| every day, 13:17 UTC (second schedule) | the two shortage lists only |
| Fridays (with the night run) | the licensed pharmacies (`WEEKLY_LISTS`) |
| the 1st of each month | the drug companies, 616 pages (`MONTHLY_LISTS`) |

By hand: steps `lists,weekly,monthly` reads the slow lists today.

**The quick check** (`sfda_web/list_quick_check.py`). A full crawl of a list reads every page several times,
because the site's order is unstable: about an hour a day, while the eight daily lists gained one row
between 17 and 23 November 2026. With `--quick` the crawler first reads two pages, the first and the last.
When the total they give equals the last complete run's and every row on both pages is already known, the
list has not changed: that run's rows are written as today's (`mode: quick_check_unchanged`, `reused_from`
in the manifest) and the crawl is skipped. A new row, an edited row (a row's key includes a hash of its
cells) or a removed row changes the total or those pages. New rows appear on the first page (the RMM row of
2026-11-23 was on page 0). What it cannot see is an edit in the middle with the same total, so a full crawl
still runs when the last one is a week old (`full_crawl_at` in the manifest), when there is no earlier
complete run, and whenever a page looks odd. Tried for real on 2026-11-24: DHPC unchanged after 2 requests,
105 rows reused, 37 seconds.

**Safeguards.** Two runs never overlap (`concurrency`). On Fridays (the full-load day) and when a
manual run sets the input `backup`, the `catalog`, `search` and `interactions` schemas are copied with
`pg_dump` and kept two days as an artifact (`database-before-refresh`); they hold public registry data
only, never accounts. The other nights load only the drugs that changed, and rely on Neon's own
restore window (6 hours on the free plan). Before 2026-12-11 the copy ran every night; once a week
cuts its share of the 5 GB monthly transfer by about six sevenths. The code refuses a list under 85% of the baseline, never withdraws more
than 50 drugs at once, and never withdraws after a partial run. A step that fails does not stop the next
one, but the job ends red and GitHub e-mails the owner; `ATTENTION.md` and the job summary say what was not
checked. The state of the last runs (`data/sfda`, `data/lists`) is kept with `actions/cache`.

**Restoring.** Download the artifact, then load it with `pg_restore --data-only --single-transaction` after
emptying the tables (the same way `scripts/db_copy_remote.sh` loads), or ask for a branch restore in Neon.

**Secrets stay in the steps that use them.** The job environment holds no secret, so checkout,
setup-uv, the installs and the uploads never see one. The first step fails a drug run whose database,
JWT or SMTP secret is empty, because a missing mail secret would otherwise only make `notify-emails`
exit 4, which is accepted.

**Alerts.** A failed run is red and GitHub e-mails the owner. With the optional secret
`PHARMAVIQUE_ALERT_EMAIL`, the run also mails that address itself through the project's SMTP account
(`scripts/send_failure_alert.py`: the run address and `ATTENTION.md`, never a log). The workflow
`refresh-watchdog.yml` runs at 06:17 UTC and fails, and mails the same way, when no daily refresh has
succeeded in 26 hours: that catches a scheduled run GitHub never started.

**Repository secrets** (Settings, Secrets and variables, Actions): `NEON_DIRECT_URL` (the direct, not the
pooled, address), `PHARMAVIQUE_JWT_SECRET` (the same value as on Vercel: it signs the unsubscribe links),
`PHARMAVIQUE_OPENROUTER_API_KEY`, `PHARMAVIQUE_CLOUDFLARE_API_TOKEN`, `PHARMAVIQUE_CLOUDFLARE_ACCOUNT_ID`
(embeddings), and the e-mail settings `PHARMAVIQUE_EMAIL_BACKEND`, `PHARMAVIQUE_EMAIL_FROM`,
`PHARMAVIQUE_SMTP_HOST`, `PHARMAVIQUE_SMTP_PORT`, `PHARMAVIQUE_SMTP_USERNAME`, `PHARMAVIQUE_SMTP_PASSWORD`;
optional `PHARMAVIQUE_ALERT_EMAIL` (the owner's own address, for the failure mail).

**The run state cache** (`refresh-state-<run id>`, restored by prefix) was measured on 2026-12-11:
24 entries, 2,521 MB of the repository's 10 GB, 22 of them refresh state. GitHub drops an entry not
read for 7 days, so it stays bounded and there is no pruning job; check `gh cache list` if it nears
the limit.

## Not covered

- **OCR of scanned PDFs** (`sfda-list-ocr`, the `knowledge-ocr` step) reads the new knowledge rows'
  scanned documents with the Cloudflare OCR, using the Cloudflare secrets the workflow already has; without
  them it exits 8 and the documents are added without text.
- **Pictures** of new drugs are not refreshed by this workflow.
- Neon compute is awake for the whole run: about two hours a day is about 15 of the 100 free CU-hours a month.
- The Windows task `PharmaviqueDailyRefresh` writes to the local database; once this workflow has run
  correctly it is switched off so the two never drift apart.

## Structured events (2026-11-25)

Besides `summary.md`, each run writes `data/refresh/<date>/events.jsonl`: one JSON line per step
(`event`, `time`, `step`, `exit_code`, `minutes`, `failed`) and a last `run` line (`steps`,
`failed_steps`). It holds numbers, step names and flags only, never log text. It is uploaded with the
other logs (artifact `refresh-logs`). A failed run still fails the job, so GitHub e-mails the owner:
that is the only alert, by the owner's choice (Phase 0, item 2). The cause of the exit code 3 of
2026-11-21 was a lost connection, and the script already waits and resumes the same run up to three
times for that case (a block or a robots.txt refusal is never retried).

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

## The failed runs (diagnosed 2026-12-11)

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

A failed step now names itself: one `::error` annotation per step (`daily refresh: <step>`), the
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
| `lists-crawl`, `lists-load` | the list queue stopped, or no list had enough rows to load | `steps=lists` |
| `knowledge-*` | the documents, chunks or embeddings of the new knowledge rows | `steps=lists` with `fast_lists=dhpc,safety-alert,drugs-circulars,rmm,safety-labeling` |
| `STEPS` | a typo in the steps input | the right steps |
| the secret guard step | a secret is missing or empty | add the secret, then the same inputs |
| no annotation, the job stopped at 330 minutes | the run was too slow that night | `steps=lists`, then `steps=drugs` |

Every one is safe to repeat: the run id is `update-<date>` or `lists-<date>` in UTC, so a re-run on
the same UTC day resumes the same run from the cache, and `sfda-load` takes only what changed since
the run last loaded. The app's refresh page accepts the same exit codes as the script
(`OK_EXIT_CODES` in `analytics/domain/refresh.py`).
