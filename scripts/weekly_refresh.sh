#!/usr/bin/env bash
# The weekly refresh (GitHub Actions, or by hand): the drug registry and the SFDA lists. It writes
# to whatever PHARMAVIQUE_DATABASE_URL points at (Neon in production).
#
#   bash scripts/weekly_refresh.sh                       # drugs and lists
#   STEPS=lists FAST_LISTS=drug-shortage bash scripts/weekly_refresh.sh   # a short trial
#   STEPS=lists,monthly bash scripts/weekly_refresh.sh   # also the drug companies, today
#   STEPS=names bash scripts/weekly_refresh.sh           # only store the look-alike names again
#
# Once a week (owner's decision 2026-12-22; it was daily before): the drugs and the lists below. The
# drug companies (616 pages, MONTHLY_LISTS) join in the first week of a month. Lists are read with
# --quick: a list whose total and first and last page did not change in the last week is not
# crawled again.
#
# SFDA's site answers HTTP 500, or a page without its table, for minutes at a time. That is why
# daily runs failed, so a crawl that stopped on it waits and resumes the same run, three times. A
# block (401, 403, 429) or a robots.txt refusal is never retried.
#
# Every step is polite (one request at a time per site, robots.txt, stops on a block) and safe to
# repeat. A failing step is logged and the next step still runs; the exit code is 1 if any step
# failed. Logs and a summary: data/refresh/<date>/. What could not be checked is in
# data/refresh/ATTENTION.md. data/refresh/COMPLETE exists only after a run that read everything: the
# workflow's retry days and its watchdog look for it, so a green but partial run cannot hide.
# Scanned PDFs of new knowledge rows are read with the Cloudflare OCR (`sfda-list-ocr`).
set -uo pipefail
cd "$(dirname "$0")/.." || { echo "cannot enter the repository root" >&2; exit 1; }

STEPS="${STEPS-drugs,lists}"   # unset means both; set but empty is refused below
# a typo (STEPS=drug) must not end as a green run that did nothing
unknown=""
for want in ${STEPS//,/ }; do
  case "$want" in
    drugs|lists|names|monthly) ;;
    *) unknown="$unknown $want" ;;
  esac
done
if [ -z "${STEPS//,/}" ] || [ -n "$unknown" ]; then
  echo "unknown step(s):${unknown:- (none given)} (allowed: drugs, lists, names, monthly)" >&2
  echo "::error title=weekly refresh: STEPS::unknown step(s):${unknown:- (none given)}"
  exit 2
fi
# Drugs whose details are read again although the list shows no change, oldest first: the whole
# registry (about 9,200) in six or seven weeks. 580 drugs took 36 minutes on 2026-12-22.
RECHECK="${RECHECK:-1500}"
# No single step may run longer (the longest, the drug crawl, took 130 minutes on 2026-12-22): one that
# hangs is stopped, counts as failed, and the next steps still run. The whole run has its own limit
# in the workflow.
STEP_LIMIT="${STEP_LIMIT:-180m}"
BASELINE="${BASELINE:-full-20261116}"
FAST_LISTS="${FAST_LISTS:-drug-shortage,drug-shortage-resolved,safety-alert,safety-labeling,drugs-circulars,dhpc,rmm,drug-approvals}"
MONTHLY_LISTS="${MONTHLY_LISTS:-drug-companies}"
# Drugs withdrawn at once. The refresh could not withdraw anything from 2026-11-16 to 2026-12-22, so
# 122 were waiting; the owner allowed them in one go (2026-12-22). The room for them ends by itself.
if [ -z "${MAX_WITHDRAWALS:-}" ]; then
  if [ "$(date -u +%Y%m%d)" -le 20270115 ]; then MAX_WITHDRAWALS=200; else MAX_WITHDRAWALS=60; fi
fi
KNOWLEDGE_LISTS="dhpc safety-alert drugs-circulars rmm safety-labeling"
stamp="$(date -u +%Y%m%d)"
logs="data/refresh/$stamp"
mkdir -p "$logs" "data/sfda"
summary="$logs/summary.md"
printf '# Weekly refresh %s\n\n| step | result | time |\n|---|---|---|\n' "$stamp" > "$summary"
events="$logs/events.jsonl"
: > "$events"
rm -f data/refresh/COMPLETE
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
# 124 (137 when it had to be killed): stopped at the limit
cli() { timeout --kill-after=60 "$STEP_LIMIT" uv run --no-sync python -X utf8 -m pharmavique.bootstrap.cli "$@"; }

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
    echo "::error title=weekly refresh: $name::$name exited $code after $minutes min"
    if [ "$code" -eq 124 ] || [ "$code" -eq 137 ]; then
      echo "::error title=weekly refresh: $name::$name was stopped at its time limit ($STEP_LIMIT)"
    fi
    diagnose "$name"
    ;;
  esac
  event "{\"event\":\"step\",\"time\":\"$(now)\",\"step\":\"${name//\"/}\",\"exit_code\":$code,\"minutes\":$minutes,\"failed\":$bad}"
  LAST_CODE=$code
}

# The rows of a list that say something. A row with several cells and at most one filled does not
# count: SFDA took 96 such rows out of safety-labeling in December 2026, and the 149 real ones then
# looked like a half-read list of 241 at every refresh.
rows() {
  [ -f "$1" ] || { echo 0; return; }
  awk '{ cells = gsub(/"value": /, "&"); empty = gsub(/"value": (""|null)/, "&")
         if (!(cells > 1 && cells - empty <= 1)) count++ } END { print count + 0 }' "$1"
}

# ---------------------------------------------------------------------------- the drug registry
if has_step drugs; then
  run="update-$stamp"
  update=(sfda-update --recheck "$RECHECK" --run-id "$run")
  baseline_id=""
  if [ -f data/sfda/latest.json ]; then
    baseline_id="$(sed -n 's/.*"run_id": *"\([^"]*\)".*/\1/p' data/sfda/latest.json)"
  fi
  # a clean checkout, or a last run whose files are gone: the committed full crawl is the baseline
  if [ -z "$baseline_id" ] || [ ! -f "data/sfda/$baseline_id/records.jsonl" ]; then
    baseline_id="$BASELINE"
  fi
  update+=(--baseline "$baseline_id")
  # 2: a partial crawl, the changes that were read are loaded and the gap is in ATTENTION.md
  step drugs-update 0,2 "${update[@]}"
  code=$LAST_CODE
  # Exit 3 after a lost connection, a server error of the site (HTTP 5xx: 2026-12-17, page 316), a
  # list page without its table (2026-12-11, page 430 of 460) or a robots.txt that timed out
  # (2026-12-04) is not a block: wait and resume the same run, which keeps the pages it read.
  attempt=0
  while [ "$code" -eq 3 ] && [ "$attempt" -lt 3 ]; do
    last_log="$logs/drugs-update.log"
    [ "$attempt" -gt 0 ] && last_log="$logs/drugs-update-retry$attempt.log"
    grep -Eq "ERR_NAME_NOT_RESOLVED|ERR_INTERNET_DISCONNECTED|ERR_NETWORK_CHANGED|ERR_CONNECTION_(RESET|REFUSED|TIMED_OUT)|ERR_TIMED_OUT|crawl stopped: (.*HTTP 5[0-9][0-9]|robots.txt could not be reached|.*no table with the expected drug list columns)" "$last_log" || break
    attempt=$((attempt + 1))
    sleep "$(( ${RESUME_WAIT:-600} * attempt ))"
    step "drugs-update-retry$attempt" 0,2 "${update[@]}"
    code=$LAST_CODE
  done
  if { [ "$code" -eq 0 ] || [ "$code" -eq 2 ]; } && [ "$attempt" -gt 0 ]; then  # recovered: the earlier tries are not failures
    failed=$((failed - attempt)); FAILED_STEPS=""
  fi
  # A partial run misses a few details pages: the same run again reads only those.
  if [ "$code" -eq 2 ]; then
    sleep "${RESUME_WAIT:-600}"
    step drugs-update-missing-pages 0,2,3 "${update[@]}"
    [ "$LAST_CODE" -eq 0 ] && code=0
  fi
  drugs_code=$code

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
      2) echo "PARTIAL: the changes that were read were loaded; the drugs listed above were not checked." ;;
      *) echo "NOTHING was loaded in this run: the database still holds the previous data. Resume with --run-id $run." ;;
    esac
  } > "$logs/attention.md"
  cp "$logs/attention.md" data/refresh/ATTENTION.md || failed=$((failed + 1))

  if [ "$code" -eq 0 ] || [ "$code" -eq 2 ]; then
    # every drug, not only the changed ones: it repairs any drift, and once a week it fits in
    # Neon's free transfer
    step drugs-load 0 sfda-load --run-id "$run" --from-records
    load_code=$LAST_CODE
    # a drug missing from two complete runs in a row is withdrawn (never after a partial run, never
    # more than MAX_WITHDRAWALS at once; exit 2 means a safeguard held and nothing was withdrawn)
    if [ "$baseline_id" != "$run" ]; then
      step drugs-withdraw 0,2 sfda-withdraw-absent --run-id "$run" --baseline "$baseline_id" \
        --max-withdrawals "$MAX_WITHDRAWALS"
    fi
    step search-reindex 0 search-reindex
    # every product's look-alike names, so the API reads one row (about two minutes)
    step similar-names 0 similar-names-rebuild
    # The load commits in batches, so a failure can leave part of the drugs in the catalog, and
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
  # the long list joins in the first week of a month (or when asked with the step "monthly")
  wanted_lists="$FAST_LISTS"
  if [ "$(date -u +%d)" -le 7 ] || has_step monthly; then wanted_lists="$wanted_lists,$MONTHLY_LISTS"; fi
  FAST_LISTS="$wanted_lists"
  step lists-crawl 0,2 sfda-lists --quick --lists "$FAST_LISTS" --run-id "$run"
  # A list the site failed on ("<list> stopped: ...") is crawled again after a wait; the lists that
  # are complete are skipped. A list that only has a gap stays as it is: its pages were all read.
  crawl_log="$logs/lists-crawl.log"
  for attempt in 1 2 3; do
    { [ "$LAST_CODE" -eq 2 ] && grep -Eq "ERROR .* stopped: " "$crawl_log"; } || break
    sleep "$(( ${RESUME_WAIT:-600} * attempt ))"
    step "lists-crawl-retry$attempt" 0,2 sfda-lists --quick --lists "$FAST_LISTS" --run-id "$run"
    crawl_log="$logs/lists-crawl-retry$attempt.log"
  done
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
        echo "::warning title=weekly refresh: $name::kept the stored list: only $new_rows of about $base_rows rows were read"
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
      # A recall names its product (register number, substances) only on its own page too: without
      # the pages no recall is linked to a product for certain.
      case ",$csv," in
        *",drugs-circulars,"*)
          earlier=""
          for dir in $(ls -d data/lists/drugs-circulars/lists-20* 2>/dev/null | sort -r); do
            if [ "$(basename "$dir")" != "$run" ] && [ -f "$dir/details.jsonl" ]; then
              earlier="$(basename "$dir")"
              break
            fi
          done
          step circular-details 0 sfda-list-details --list-run-id "$run" --lists drugs-circulars --reuse-from-run "${earlier:-lists-1}"
          ;;
      esac
      step lists-load 0 sfda-lists-load --lists "$csv" --run-id "$run"
      # new shortages and safety notices reach the people who saved those medicines
      if [ "$LAST_CODE" -eq 0 ]; then
        step alerts-relay-lists 0 outbox-relay --once
        step alerts-email-lists 0,4 notify-emails    # 4: not configured, nothing to send
      fi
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
      echo "::error title=weekly refresh: lists-load::nothing loadable: every list was empty or under 85% of the baseline"
    fi
  fi
fi

# The dates people wrote for their own boxes do not depend on what the crawl found. notify-emails also
# sends an alert whose email failed above.
if has_step drugs || has_step lists; then
  step reminders 0 reminders
  step reminders-email 0,4 notify-emails         # 4: not configured, nothing to send
fi

# Keep about a month of runs, and always the run the next one compares with.
keep=""
[ -f data/sfda/latest.json ] && keep="$(sed -n 's/.*"run_id": *"\([^"]*\)".*/\1/p' data/sfda/latest.json)"
find data/sfda -maxdepth 1 -type d -name 'update-*' ! -name "${keep:-none}" -mtime +30 -exec rm -rf {} + 2>/dev/null
find data/lists -maxdepth 2 -type d -name 'lists-20*' -mtime +30 -exec rm -rf {} + 2>/dev/null
find data/lists -maxdepth 2 -type d -name 'know-20*' -mtime +30 -exec rm -rf {} + 2>/dev/null

if [ "$failed" -eq 0 ] && [ "${drugs_code:-9}" -eq 0 ] && has_step drugs && has_step lists; then
  now > data/refresh/COMPLETE
fi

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
