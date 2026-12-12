#!/usr/bin/env bash
# The daily refresh on Linux (GitHub Actions, or cron): the same steps and safeguards as
# scripts/daily_refresh.ps1, for the drug registry and the fast SFDA lists. It writes to whatever
# PHARMAVIQUE_DATABASE_URL points at (Neon in production).
#
#   bash scripts/daily_refresh.sh                       # drugs and lists
#   STEPS=lists FAST_LISTS=drug-shortage bash scripts/daily_refresh.sh   # a short trial
#   STEPS=lists,weekly,monthly bash scripts/daily_refresh.sh   # also the slow lists, today
#   STEPS=names bash scripts/daily_refresh.sh           # only store the look-alike names again
#
# How often each list is read (owner's decision 2026-11-24):
#   every day   the drugs and the fast lists below; the shortage lists also a second time at noon
#               (the workflow's second schedule)
#   Fridays     the licensed pharmacies (WEEKLY_LISTS)
#   1st of month the drug companies, 616 pages (MONTHLY_LISTS)
# Every list is read with --quick: the first and last page are read, and when the total and those
# rows are what the last complete run had, that run's rows are reused without the full crawl. A
# full crawl still runs when the last one is a week old, and whenever the check is not sure.
#
# Every step is polite (one request at a time per site, robots.txt, stops on a block) and safe to
# repeat. A failing step is logged and the next step still runs; the exit code is 1 if any step
# failed. Logs and a summary: data/refresh/<date>/. What could not be checked is in
# data/refresh/ATTENTION.md. Not part of this script: the pictures (they need a place to be kept).
# Scanned PDFs of new knowledge rows are read with the Cloudflare OCR (`sfda-list-ocr`).
set -uo pipefail
cd "$(dirname "$0")/.." || { echo "cannot enter the repository root" >&2; exit 1; }

STEPS="${STEPS-drugs,lists}"   # unset means both; set but empty is refused below
# a typo (STEPS=drug) must not end as a green run that did nothing
unknown=""
for want in ${STEPS//,/ }; do
  case "$want" in
    drugs|lists|names|weekly|monthly) ;;
    *) unknown="$unknown $want" ;;
  esac
done
if [ -z "${STEPS//,/}" ] || [ -n "$unknown" ]; then
  echo "unknown step(s):${unknown:- (none given)} (allowed: drugs, lists, names, weekly, monthly)" >&2
  echo "::error title=daily refresh: STEPS::unknown step(s):${unknown:- (none given)}"
  exit 2
fi
RECHECK="${RECHECK:-300}"
BASELINE="${BASELINE:-full-20261116}"
FAST_LISTS="${FAST_LISTS:-drug-shortage,drug-shortage-resolved,safety-alert,safety-labeling,drugs-circulars,dhpc,rmm,drug-approvals}"
WEEKLY_LISTS="${WEEKLY_LISTS:-pharmacies}"
MONTHLY_LISTS="${MONTHLY_LISTS:-drug-companies}"
KNOWLEDGE_LISTS="dhpc safety-alert drugs-circulars rmm safety-labeling"
stamp="$(date -u +%Y%m%d)"
logs="data/refresh/$stamp"
mkdir -p "$logs" "data/sfda"
summary="$logs/summary.md"
printf '# Daily refresh %s\n\n| step | result | time |\n|---|---|---|\n' "$stamp" > "$summary"
events="$logs/events.jsonl"
: > "$events"
failed=0
LAST_CODE=0

# One JSON line per step and one for the run, for reading by a program. Only numbers, step names
# and flags: never log text (a log can hold a page's content).
event() { printf '%s
' "$1" >> "$events"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

GITHUB_STEP_SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"   # set inside Actions, absent in a local run
FAILED_STEPS=""

# What a failing step said, where the owner sees it without downloading the artifact. The repository
# is public, so only lines that look like a cause are printed, never the whole tail (a crawler log can
# hold a page's content), and database addresses are masked. The whole log stays in the artifact.
# REFRESH_DIAGNOSE=0 keeps only the annotation.
diagnose() {
  [ "${REFRESH_DIAGNOSE:-1}" = "0" ] && return 0
  local name="$1" lines
  lines="$(grep -E -i 'error|traceback|exception|blocked|refus|denied|forbidden|429|403|401|timeout|timed out|ERR_[A-Z_]+|no baseline|source changed|missing from|cannot connect|crawl stopped' "$logs/$name.log" 2>/dev/null | tail -n 8 | sed -E 's#(postgres(ql)?(\+[a-z0-9]+)?://)[^[:space:]]*#\1[redacted]#g')"
  [ -z "$lines" ] && lines="$(tail -n 3 "$logs/$name.log" 2>/dev/null | sed -E 's#(postgres(ql)?(\+[a-z0-9]+)?://)[^[:space:]]*#\1[redacted]#g')"
  {
    printf '\n### %s exited non-zero\n```\n' "$name"
    printf '%s\n' "$lines"
    printf '```\n'
  } >> "$GITHUB_STEP_SUMMARY"
}

has_step() { case ",$STEPS," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }
cli() { uv run --no-sync python -X utf8 -m pharmavique.bootstrap.cli "$@"; }

# step <name> <exit codes that are not failures, comma separated> <cli arguments...>
step() {
  local name="$1" ok="$2"
  shift 2
  local started code minutes
  started="$(date +%s)"
  cli "$@" > "$logs/$name.log" 2>&1
  code=$?
  minutes="$(( ($(date +%s) - started) / 60 ))"
  echo "| $name | exit $code | $minutes min |" >> "$summary"
  local bad=false
  case ",$ok," in *",$code,"*) ;; *)
    failed=$((failed + 1)); bad=true; FAILED_STEPS="$FAILED_STEPS $name(exit $code)"
    echo "::error title=daily refresh: $name::$name exited $code after $minutes min"
    diagnose "$name"
    ;;
  esac
  event "{\"event\":\"step\",\"time\":\"$(now)\",\"step\":\"${name//\"/}\",\"exit_code\":$code,\"minutes\":$minutes,\"failed\":$bad}"
  LAST_CODE=$code
}

rows() { [ -f "$1" ] && wc -l < "$1" | tr -d ' ' || echo 0; }

# ---------------------------------------------------------------------------- the drug registry
if has_step drugs; then
  run="update-$stamp"
  update=(sfda-update --recheck "$RECHECK" --run-id "$run")
  baseline_id=""
  if [ -f data/sfda/latest.json ]; then
    baseline_id="$(python3 -c "import json; print(json.load(open('data/sfda/latest.json'))['run_id'])")"
  else
    # a clean checkout has no earlier run: the committed full crawl is the baseline
    baseline_id="$BASELINE"
    update+=(--baseline "$baseline_id")
  fi
  # 2: a partial crawl, the changes that were read are loaded and the gap is in ATTENTION.md
  step drugs-update 0,2 "${update[@]}"
  code=$LAST_CODE
  # Exit 3 after a lost connection is not a block by the site: wait and resume the same run. The
  # same for a list page that SFDA served without its table (an error page, after HTTP 500s on
  # other pages): the run of 2026-12-11 stopped on page 430 of 460 that way. And for robots.txt
  # that timed out through all its retries (2026-12-04). A resumed run keeps the pages it read. A block (401, 403, 429) or a robots.txt refusal is never retried.
  attempt=0
  while [ "$code" -eq 3 ] && [ "$attempt" -lt 3 ]; do
    last_log="$logs/drugs-update.log"
    [ "$attempt" -gt 0 ] && last_log="$logs/drugs-update-retry$attempt.log"
    grep -Eq "ERR_NAME_NOT_RESOLVED|ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_CONNECTION_(RESET|REFUSED|TIMED_OUT)|ERR_TIMED_OUT|crawl stopped: (robots.txt could not be reached|.*no table with the expected drug list columns)" "$last_log" || break
    attempt=$((attempt + 1))
    sleep "${RESUME_WAIT:-600}"
    step "drugs-update-retry$attempt" 0 "${update[@]}"
    code=$LAST_CODE
  done
  if [ "$code" -eq 0 ] && [ "$attempt" -gt 0 ]; then  # recovered: the earlier tries are not failures
    failed=$((failed - attempt)); FAILED_STEPS=""
  fi

  {
    echo "# Needs attention $stamp"; echo
    echo "drugs-update exit code: $code"
    if [ -f "data/sfda/$run/manifest.json" ]; then
      python3 - "data/sfda/$run/manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1], encoding="utf-8"))
print("run status:", m.get("status"))
print("drug detail pages that could not be fetched:", len(m.get("failures") or {}))
print("list gap (drugs the pager promised but no pass returned):", (m.get("list_completeness") or {}).get("gap", "unknown"))
if m.get("failures"):
    print("  those drugs keep their OLD details and old fetched_at; they are retried at the next run")
PY
    fi
    case "$code" in
      0) echo "Everything was read; nothing is outstanding." ;;
      2) echo "PARTIAL: the changes that were read were loaded; the drugs listed above were not checked today." ;;
      *) echo "NOTHING was loaded today: the database still holds the previous data. Resume with --run-id $run." ;;
    esac
  } > "$logs/attention.md"
  cp "$logs/attention.md" data/refresh/ATTENTION.md || failed=$((failed + 1))

  if [ "$code" -eq 0 ] || [ "$code" -eq 2 ]; then
    # Only the drugs that changed since the run last loaded: a full load reads every stored drug back
    # from Neon (about 9,200) and Neon bills that transfer. Fridays load everything, which repairs any
    # drift (a load that failed half way, a database restored from an older copy).
    load=(sfda-load --run-id "$run" --from-records)
    loaded_id=""
    if [ -f data/sfda/loaded.json ]; then
      loaded_id="$(sed -n 's/.*"run_id": *"\([^"]*\)".*/\1/p' data/sfda/loaded.json)"
    fi
    if [ -n "$loaded_id" ] && [ "$loaded_id" != "$run" ] && [ -f "data/sfda/$loaded_id/records.jsonl" ]        && [ "${FULL_LOAD:-$(date -u +%u)}" != "5" ]; then
      load+=(--changed-since "$loaded_id")
    fi
    step drugs-load 0 "${load[@]}"
    load_code=$LAST_CODE
    if [ "$load_code" -eq 0 ]; then
      printf '{"run_id": "%s"}
' "$run" > data/sfda/loaded.json
    fi
    # a drug missing from two complete runs in a row is withdrawn (never after a partial run, never
    # more than 50 at once; exit 2 means a safeguard held and nothing was withdrawn)
    if [ "$baseline_id" != "$run" ]; then
      step drugs-withdraw 0,2 sfda-withdraw-absent --run-id "$run" --baseline "$baseline_id"
    fi
    step search-reindex 0 search-reindex
    # every product's look-alike names, so the API reads one row (about two minutes)
    step similar-names 0 similar-names-rebuild
    # The load commits in batches, so a failure can leave part of today's drugs in the catalog, and
    # a notification sent from a half-loaded catalog cannot be recalled: notify only after a whole
    # load (2026-11-29 sent them after a refused load).
    if [ "$load_code" -eq 0 ]; then
      step alerts-relay 0 outbox-relay --once
      step alerts-email 0,4 notify-emails        # 4: not configured, nothing to send
    else
      echo "| alerts-relay | skipped: the load exited $load_code | |" >> "$summary"
      echo "| alerts-email | skipped: the load exited $load_code | |" >> "$summary"
      echo "alerts were NOT sent: the load did not finish (exit $load_code). A re-run of steps=drugs finishes it." >> "$logs/attention.md"
      cp "$logs/attention.md" data/refresh/ATTENTION.md || failed=$((failed + 1))
    fi
    step analytics-rebuild 0 analytics-rebuild
    step cache-invalidate 0,4 cache-invalidate # 4: no shared cache in this deployment
  fi
fi

# the look-alike names alone, without a crawl (STEPS=names): after a migration, or to fill them now
if has_step names; then
  step similar-names 0 similar-names-rebuild
fi

# ---------------------------------------------------------------------------- the fast lists
if has_step lists; then
  run="lists-$stamp"
  # the slow lists join on their day (or when asked with the steps "weekly" and "monthly")
  wanted_lists="$FAST_LISTS"
  if [ "$(date -u +%u)" = "5" ] || has_step weekly; then wanted_lists="$wanted_lists,$WEEKLY_LISTS"; fi
  if [ "$(date -u +%d)" = "01" ] || has_step monthly; then wanted_lists="$wanted_lists,$MONTHLY_LISTS"; fi
  FAST_LISTS="$wanted_lists"
  step lists-crawl 0,2 sfda-lists --quick --lists "$FAST_LISTS" --run-id "$run"
  if [ "$LAST_CODE" -eq 0 ] || [ "$LAST_CODE" -eq 2 ]; then
    # load only the lists whose new crawl has at least 85% of the baseline's rows, so a half-read
    # list can never shrink what the database holds
    loadable=()
    IFS=',' read -ra wanted <<< "$FAST_LISTS"
    for name in "${wanted[@]}"; do
      base_rows="$(rows "data/lists/$name/lists-1/records.jsonl")"
      new_rows="$(rows "data/lists/$name/$run/records.jsonl")"
      if [ "$new_rows" -gt 0 ] && [ "$new_rows" -ge $(( base_rows * 85 / 100 )) ]; then
        loadable+=("$name")
      else
        echo "| lists-load $name | skipped: $new_rows rows, baseline $base_rows | |" >> "$summary"
      fi
    done
    if [ "${#loadable[@]}" -gt 0 ]; then
      csv="$(IFS=,; echo "${loadable[*]}")"
      # The shortage lists name the affected trade names only on a detail page. Without them every
      # product with the ingredient would look short, so the pages are read before the load; the
      # rows that did not change keep the pages of the earlier run, only new rows are fetched.
      shortage=()
      for name in drug-shortage drug-shortage-resolved; do
        case ",$csv," in *",$name,"*) shortage+=("$name") ;; esac
      done
      if [ "${#shortage[@]}" -gt 0 ]; then
        earlier=""
        for dir in $(ls -d data/lists/drug-shortage/lists-* 2>/dev/null | sort -r); do
          if [ "$(basename "$dir")" != "$run" ] && [ -f "$dir/details.jsonl" ]; then
            earlier="$(basename "$dir")"
            break
          fi
        done
        scsv="$(IFS=,; echo "${shortage[*]}")"
        step shortage-details 0 sfda-list-details --list-run-id "$run" --lists "$scsv" --reuse-from-run "${earlier:-lists-1}"
      fi
      step lists-load 0 sfda-lists-load --lists "$csv" --run-id "$run"
      step cache-invalidate-lists 0,4 cache-invalidate
      # The assistant's cited passages: only rows that have no chunks yet get their documents read,
      # and their chunks are ADDED (a plain build would replace full chunks with thin ones).
      knowledge=()
      for name in $KNOWLEDGE_LISTS; do
        case ",$csv," in *",$name,"*) knowledge+=("$name") ;; esac
      done
      if [ "${#knowledge[@]}" -gt 0 ]; then
        kcsv="$(IFS=,; echo "${knowledge[*]}")"
        into="know-$stamp"
        step knowledge-new-rows 0 knowledge-new-rows --run-id "$run" --into "$into" --lists "$kcsv"
        if grep -Eq "total new rows: [1-9][0-9]*" "$logs/knowledge-new-rows.log"; then
          step knowledge-details 0 sfda-list-details --list-run-id "$into" --lists "$kcsv"
          step knowledge-files 0 sfda-list-files --list-run-id "$into" --lists "$kcsv"
          step knowledge-texts 0 sfda-list-texts --list-run-id "$into" --lists "$kcsv"
          # scanned PDFs and pictures get their text from the Cloudflare OCR (exit 8: no account)
          step knowledge-ocr 0,8 sfda-list-ocr --list-run-id "$into" --lists "$kcsv"
          step knowledge-build 0 knowledge-build --run-id "$into" --lists "$kcsv" --additive
          step knowledge-embed 0 knowledge-embed
          # cached assistant answers may cite the passages that just changed (speed plan D12)
          step cache-invalidate-knowledge 0,4 cache-invalidate
        fi
      fi
    else
      echo "| lists-load | nothing loadable: every list was empty or under 85% of the baseline | |" >> "$summary"
      failed=$((failed + 1)); FAILED_STEPS="$FAILED_STEPS lists-load(nothing loadable)"
      echo "::error title=daily refresh: lists-load::nothing loadable: every list was empty or under 85% of the baseline"
    fi
  fi
fi

# keep only the last few runs: the next day compares with the latest complete one
find data/sfda -maxdepth 1 -type d -name 'update-*' -mtime +4 -exec rm -rf {} + 2>/dev/null
find data/lists -maxdepth 2 -type d -name 'lists-20*' -mtime +4 -exec rm -rf {} + 2>/dev/null
find data/lists -maxdepth 2 -type d -name 'know-20*' -mtime +4 -exec rm -rf {} + 2>/dev/null

event "{\"event\":\"run\",\"time\":\"$(now)\",\"steps\":\"${STEPS//\"/}\",\"failed_steps\":$failed}"

cat "$summary"
{
  printf '\n## Failed steps\n\n'
  if [ "$failed" -gt 0 ]; then
    printf '%s step(s) failed:%s\n' "$failed" "$FAILED_STEPS"
  else
    printf 'none\n'
  fi
} >> "$GITHUB_STEP_SUMMARY"
if [ "$failed" -gt 0 ]; then
  echo "$failed step(s) failed:$FAILED_STEPS (the step logs are in the refresh-logs artifact)" >&2
  exit 1
fi
exit 0
