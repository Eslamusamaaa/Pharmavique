"""The weekly refresh script must not call a partial drug crawl a failure.

A partial crawl (exit code 2) is loaded and reported in ATTENTION.md; the withdrawal safeguard
holds.
Only a step that really failed (nothing loaded) turns the run red.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")

# a stand-in for `uv run --no-sync python -X utf8 -m pharmavique.bootstrap.cli <command> ...`
FAKE_UV = """#!/usr/bin/env bash
echo "$@"
command="$8"
[ "$command" = "${FAKE_HANGS:-}" ] && exec sleep 60
case "$command" in
  sfda-update)
    # one exit code per call (FAKE_UPDATE_CODES=3,0: stopped, then resumed to the end)
    calls=$(( $(cat .update-calls 2>/dev/null || echo 0) + 1 ))
    echo "$calls" > .update-calls
    codes="${FAKE_UPDATE_CODES:-${FAKE_UPDATE_CODE:-0}}"
    code="$(echo "$codes" | cut -d, -f"$calls")"
    [ -n "${FAKE_UPDATE_MESSAGE:-}" ] && echo "$FAKE_UPDATE_MESSAGE"
    exit "${code:-${codes##*,}}" ;;
  sfda-lists)
    calls=$(( $(cat .lists-calls 2>/dev/null || echo 0) + 1 ))
    echo "$calls" > .lists-calls
    code="$(echo "${FAKE_LISTS_CODES:-0}" | cut -d, -f"$calls")"
    [ "$calls" -eq 1 ] && [ -n "${FAKE_LISTS_MESSAGE:-}" ] && echo "$FAKE_LISTS_MESSAGE"
    if [ "${code:-0}" -eq 0 ] && [ -z "${FAKE_LISTS_EMPTY:-}" ]; then
      run="${!#}"
      mkdir -p "data/lists/drug-shortage/$run"
      if [ -f new-rows.jsonl ]; then cp new-rows.jsonl "data/lists/drug-shortage/$run/records.jsonl"
      else echo '{}' > "data/lists/drug-shortage/$run/records.jsonl"; fi
    fi
    exit "${code:-0}" ;;
  cache-invalidate|notify-emails) exit 4 ;;
  sfda-withdraw-absent) exit 2 ;;
  *) exit "${FAKE_OTHER_CODE:-0}" ;;
esac
"""


def run_script(
    tmp_path: Path, update_code: int, other_code: int = 0, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / "weekly_refresh.sh"
    script.write_bytes(
        (ROOT / "scripts" / "weekly_refresh.sh").read_bytes().replace(b"\r\n", b"\n")
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(FAKE_UV, encoding="utf-8", newline="\n")
    uv.chmod(uv.stat().st_mode | stat.S_IEXEC)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "STEPS": "drugs",
        "FAKE_UPDATE_CODE": str(update_code),
        "FAKE_OTHER_CODE": str(other_code),
        "RESUME_WAIT": "0",
        # in CI the real job summary must not collect the fake runs
        "GITHUB_STEP_SUMMARY": "",
        **(extra_env or {}),
    }
    assert BASH is not None
    return subprocess.run(  # noqa: S603
        [BASH, "scripts/weekly_refresh.sh"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_a_partial_drug_crawl_is_loaded_and_is_not_a_failure(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=2)
    assert "| drugs-load | exit 0 |" in result.stdout
    assert result.returncode == 0, result.stdout


def test_a_complete_drug_crawl_succeeds(tmp_path: Path) -> None:
    assert run_script(tmp_path, update_code=0).returncode == 0


def test_a_drug_crawl_that_loaded_nothing_is_a_failure(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=1)
    assert "drugs-load" not in result.stdout
    assert result.returncode == 1


def test_a_step_after_the_crawl_that_fails_is_a_failure(tmp_path: Path) -> None:
    assert run_script(tmp_path, update_code=0, other_code=1).returncode == 1


def test_the_reminders_are_made_and_emailed_even_when_nothing_was_crawled(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=1)
    assert "| reminders | exit 0 |" in result.stdout
    assert "| reminders-email | exit 4 |" in result.stdout


def events(tmp_path: Path) -> list[dict[str, object]]:
    (day,) = (tmp_path / "data" / "refresh").glob("20*")
    lines = (day / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_every_step_writes_one_json_event(tmp_path: Path) -> None:
    run_script(tmp_path, update_code=2)

    steps = [e for e in events(tmp_path) if e["event"] == "step"]
    assert [e["step"] for e in steps][:3] == [
        "drugs-update",
        "drugs-update-missing-pages",
        "drugs-load",
    ]
    update = steps[0]
    assert update["exit_code"] == 2
    assert update["failed"] is False  # a partial crawl is not a failure
    assert isinstance(update["minutes"], int)
    assert str(update["time"]).endswith("Z")


def test_a_failed_step_is_marked_failed_in_the_events_and_the_run_line_counts_it(
    tmp_path: Path,
) -> None:
    run_script(tmp_path, update_code=0, other_code=1)

    found = events(tmp_path)
    failed = [e for e in found if e["event"] == "step" and e["failed"] is True]
    assert failed
    run = found[-1]
    assert run["event"] == "run"
    assert run["failed_steps"] == len(failed)  # the run line agrees with the steps
    assert run["steps"] == "drugs"


def test_the_events_never_hold_log_text(tmp_path: Path) -> None:
    run_script(tmp_path, update_code=0)

    for event in events(tmp_path):
        assert set(event) <= {
            "event",
            "time",
            "step",
            "exit_code",
            "minutes",
            "failed",
            "failed_steps",
            "steps",
        }


def load_log(tmp_path: Path) -> str:
    (day,) = (tmp_path / "data" / "refresh").glob("20*")
    return (day / "drugs-load.log").read_text(encoding="utf-8")


def test_the_weekly_load_always_takes_every_drug(tmp_path: Path) -> None:
    run_script(tmp_path, update_code=0)

    assert "sfda-load" in load_log(tmp_path)
    assert "--changed-since" not in load_log(tmp_path)


def test_a_server_error_of_the_site_is_resumed(tmp_path: Path) -> None:
    # run 50000062123 (2026-12-17): page 316 answered HTTP 500 three times in 90 seconds
    result = run_script(
        tmp_path,
        update_code=3,
        extra_env={
            "FAKE_UPDATE_CODES": "3,3,0",
            "FAKE_UPDATE_MESSAGE": "ERROR crawl stopped: https://www.sfda.gov.sa/en/drugs-list"
            "?page=316: HTTP 500 (run update-20261217 can be resumed with --run-id)",
        },
    )
    assert "| drugs-update-retry2 | exit 0 |" in result.stdout
    assert "| drugs-load | exit 0 |" in result.stdout
    assert result.returncode == 0, result.stdout


def test_a_partial_drug_crawl_is_resumed_once_for_its_missing_pages(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=2, extra_env={"FAKE_UPDATE_CODES": "2,0"})

    assert "| drugs-update-missing-pages | exit 0 |" in result.stdout
    assert result.returncode == 0, result.stdout


LISTS = {"STEPS": "lists", "FAST_LISTS": "drug-shortage", "MONTHLY_LISTS": "drug-shortage"}


def test_a_list_the_site_failed_on_is_crawled_again(tmp_path: Path) -> None:
    # run 49522649424 (2026-12-15): both shortage lists came back without their table
    result = run_script(
        tmp_path,
        update_code=0,
        extra_env={
            **LISTS,
            "FAKE_LISTS_CODES": "2,0",
            "FAKE_LISTS_MESSAGE": "ERROR drug-shortage stopped: https://www.sfda.gov.sa/en/x: "
            "no table with a header row was found (resume with --run-id lists-20261215)",
        },
    )
    assert "| lists-crawl-retry1 | exit 0 |" in result.stdout
    assert "| lists-load | exit 0 |" in result.stdout
    assert result.returncode == 0, result.stdout


def test_a_list_with_a_known_gap_is_not_crawled_again(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=0, extra_env={**LISTS, "FAKE_LISTS_CODES": "2,0"})

    assert "lists-crawl-retry" not in result.stdout


def complete_marker(tmp_path: Path) -> bool:
    return (tmp_path / "data" / "refresh" / "COMPLETE").exists()


def test_only_a_whole_run_leaves_the_complete_marker(tmp_path: Path) -> None:
    whole = {**LISTS, "STEPS": "drugs,lists"}
    for name, code, extra, expected in (
        ("whole", 0, whole, True),
        ("partial", 2, whole, False),  # green, but the retry of the next day must run
        ("failed", 1, whole, False),
        ("drugs-only", 0, {"STEPS": "drugs"}, False),
    ):
        folder = tmp_path / name
        folder.mkdir()
        run_script(folder, update_code=code, extra_env=extra)
        assert complete_marker(folder) is expected, name


def test_the_committed_baseline_is_used_when_the_last_complete_run_is_gone(tmp_path: Path) -> None:
    sfda = tmp_path / "data" / "sfda"
    sfda.mkdir(parents=True)
    (sfda / "latest.json").write_text('{"run_id": "update-20261201"}', encoding="utf-8")

    run_script(tmp_path, update_code=0)

    (day,) = (tmp_path / "data" / "refresh").glob("20*")
    log = (day / "drugs-update.log").read_text(encoding="utf-8")
    assert "--baseline full-20261116" in log


def test_the_run_the_next_one_compares_with_is_never_cleaned_up(tmp_path: Path) -> None:
    sfda = tmp_path / "data" / "sfda"
    long_ago = time.time() - 90 * 86400
    for run_id in ("update-20260901", "update-20260908"):
        (sfda / run_id).mkdir(parents=True)
        (sfda / run_id / "records.jsonl").write_text("{}\n", encoding="utf-8")
        os.utime(sfda / run_id, (long_ago, long_ago))
    (sfda / "latest.json").write_text('{"run_id": "update-20260908"}', encoding="utf-8")

    run_script(tmp_path, update_code=0)

    assert (sfda / "update-20260908").exists()
    assert not (sfda / "update-20260901").exists()


SFDA_PAGE_WITHOUT_TABLE = (
    "ERROR crawl stopped: https://www.sfda.gov.sa/en/drugs-list?page=430: no table with the"
    " expected drug list columns was found (run update-20261211 can be resumed with --run-id)"
)


def test_a_list_page_served_without_its_table_is_resumed(tmp_path: Path) -> None:
    # run 48825523709 (2026-12-11): pages 0 to 429 parsed, page 430 came back without the table
    # three times, and nothing was loaded although resuming the same run would have finished it
    result = run_script(
        tmp_path,
        update_code=3,
        extra_env={
            "FAKE_UPDATE_CODES": "3,0",
            "FAKE_UPDATE_MESSAGE": SFDA_PAGE_WITHOUT_TABLE,
            "RESUME_WAIT": "0",
        },
    )
    assert "| drugs-update-retry1 | exit 0 |" in result.stdout
    assert "| drugs-load | exit 0 |" in result.stdout
    assert result.returncode == 0, result.stdout


def test_a_block_by_the_site_is_never_resumed(tmp_path: Path) -> None:
    result = run_script(
        tmp_path,
        update_code=3,
        extra_env={
            "FAKE_UPDATE_CODES": "3,0",
            "FAKE_UPDATE_MESSAGE": "ERROR the site blocked the crawl: HTTP 403; stopping the queue",
            "RESUME_WAIT": "0",
        },
    )
    assert "drugs-update-retry" not in result.stdout
    assert "drugs-load" not in result.stdout
    assert result.returncode == 1


def test_an_unreachable_robots_txt_is_resumed(tmp_path: Path) -> None:
    result = run_script(
        tmp_path,
        update_code=3,
        extra_env={
            "FAKE_UPDATE_CODES": "3,0",
            "FAKE_UPDATE_MESSAGE": "ERROR crawl stopped: robots.txt could not be reached (timeout)",
            "RESUME_WAIT": "0",
        },
    )
    assert "| drugs-update-retry1 | exit 0 |" in result.stdout
    assert result.returncode == 0, result.stdout


def test_an_unknown_step_is_refused_instead_of_a_green_run_that_did_nothing(
    tmp_path: Path,
) -> None:
    result = run_script(tmp_path, update_code=0, extra_env={"STEPS": "drug"})

    assert result.returncode == 2
    assert "unknown step(s): drug" in result.stderr


def test_an_empty_step_list_is_refused(tmp_path: Path) -> None:
    assert run_script(tmp_path, update_code=0, extra_env={"STEPS": ""}).returncode == 2


def test_the_names_step_alone_still_succeeds(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=0, extra_env={"STEPS": "names"})

    assert "| similar-names | exit 0 |" in result.stdout
    assert result.returncode == 0


def test_a_lists_run_with_nothing_loadable_is_a_failure(tmp_path: Path) -> None:
    # the fake crawl writes no records, as a crawl that read zero rows would
    result = run_script(
        tmp_path,
        update_code=0,
        extra_env={"STEPS": "lists", "FAST_LISTS": "drug-shortage", "FAKE_LISTS_EMPTY": "1"},
    )

    assert "nothing loadable" in result.stdout
    assert result.returncode == 1


def list_rows(*cells: tuple[str | None, ...]) -> str:
    return "".join(
        json.dumps({"list": [{"label": f"c{n}", "value": v} for n, v in enumerate(row)]}) + "\n"
        for row in cells
    )


@pytest.mark.parametrize(
    ("read_again", "loaded"),
    [
        (6, True),  # only the rows that stated nothing are gone
        (3, False),  # half of the real rows are missing: the stored list is kept
    ],
)
def test_rows_that_state_nothing_do_not_count_when_a_list_is_compared(
    tmp_path: Path, read_again: int, loaded: bool
) -> None:
    """SFDA took 96 empty rows (a substance name and nothing else) out of the labeling updates in
    December 2026, so the 149 real rows looked like a half-read list of 241 at every refresh."""
    real = [(f"drug {n}", "brand", "4.8") for n in range(6)]
    empty: list[tuple[str | None, ...]] = [(f"drug {n}", "", None) for n in range(6)]
    baseline = tmp_path / "data" / "lists" / "drug-shortage" / "lists-1"
    baseline.mkdir(parents=True)
    (baseline / "records.jsonl").write_text(
        list_rows(*real, *empty), encoding="utf-8", newline="\n"
    )
    (tmp_path / "new-rows.jsonl").write_text(
        list_rows(*real[:read_again]), encoding="utf-8", newline="\n"
    )

    result = run_script(
        tmp_path, update_code=0, extra_env={"STEPS": "lists", "FAST_LISTS": "drug-shortage"}
    )

    assert ("| lists-load | exit 0 |" in result.stdout) is loaded, result.stdout
    assert ("lists-load drug-shortage | skipped: 3 rows, baseline 6" in result.stdout) is not loaded


def step_summary(
    tmp_path: Path, update_code: int, extra_env: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], str]:
    summary = tmp_path / "step-summary.md"
    env = {"GITHUB_STEP_SUMMARY": str(summary), **(extra_env or {})}
    result = run_script(tmp_path, update_code=update_code, extra_env=env)
    return result, summary.read_text(encoding="utf-8")


def test_a_failed_step_is_named_in_an_annotation_and_the_job_summary(tmp_path: Path) -> None:
    result, summary = step_summary(tmp_path, update_code=1)

    assert "::error title=weekly refresh: drugs-update::drugs-update exited 1" in result.stdout
    assert "### drugs-update exited non-zero" in summary
    assert summary.rstrip().endswith("1 step(s) failed: drugs-update(exit 1)")
    assert "drugs-update(exit 1)" in result.stderr


def test_a_green_run_says_no_step_failed(tmp_path: Path) -> None:
    result, summary = step_summary(tmp_path, update_code=0)

    assert result.returncode == 0
    assert "::error" not in result.stdout
    assert summary.rstrip().endswith("none")


def test_the_diagnosis_masks_a_database_address(tmp_path: Path) -> None:
    _, summary = step_summary(
        tmp_path,
        update_code=1,
        extra_env={"FAKE_UPDATE_MESSAGE": "error: cannot connect to postgresql://u:pw@host/db"},
    )

    assert "postgresql://[redacted]" in summary
    assert "pw@host" not in summary


def test_a_run_outside_actions_still_prints_the_table(tmp_path: Path) -> None:
    env_without = {"GITHUB_STEP_SUMMARY": ""}
    result = run_script(tmp_path, update_code=1, extra_env=env_without)

    assert "| drugs-update | exit 1 |" in result.stdout
    assert result.returncode == 1


def test_a_failed_load_sends_no_alerts(tmp_path: Path) -> None:
    result = run_script(tmp_path, update_code=0, other_code=1)

    assert "| alerts-relay | skipped: the load exited 1 |" in result.stdout
    assert "| alerts-email | skipped: the load exited 1 |" in result.stdout
    (day,) = (tmp_path / "data" / "refresh").glob("20*")
    assert not (day / "alerts-relay.log").exists()
    attention = (tmp_path / "data" / "refresh" / "ATTENTION.md").read_text(encoding="utf-8")
    assert "alerts were NOT sent" in attention


def test_a_step_that_hangs_is_stopped_at_its_limit_and_the_next_steps_still_run(
    tmp_path: Path,
) -> None:
    started = time.monotonic()
    result = run_script(
        tmp_path, update_code=0, extra_env={"FAKE_HANGS": "search-reindex", "STEP_LIMIT": "2s"}
    )

    assert time.monotonic() - started < 50  # the hanging step alone would take 60 seconds
    assert "search-reindex was stopped at its time limit (2s)" in result.stdout
    assert "| similar-names | exit 0 |" in result.stdout
    assert result.returncode == 1


def test_the_workflow_limits_the_refresh_and_leaves_time_to_report_a_stop() -> None:
    # A step that runs out of time fails, so the alert email goes out; a job that runs out of time
    # is cancelled, and `if: failure()` is then false.
    text = (ROOT / ".github" / "workflows" / "weekly-refresh.yml").read_text(encoding="utf-8")
    job = re.search(r"^  refresh:\n(?:.*\n)*?    timeout-minutes: (\d+)", text, re.MULTILINE)
    step = re.search(r"^      - name: Refresh\n        timeout-minutes: (\d+)", text, re.MULTILINE)

    assert job is not None
    assert step is not None
    assert int(step[1]) <= 240
    assert int(job[1]) >= int(step[1]) + 20


@pytest.mark.parametrize("workflow", ["ci.yml", "sfda-probe.yml", "weekly-refresh.yml"])
def test_a_browser_download_that_hangs_is_stopped_and_tried_again(workflow: str) -> None:
    # 2026-12-22: it hung for 14 minutes on GitHub until the whole job was cancelled
    text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    limited = "timeout --kill-after=30 300 uv run playwright install --with-deps chromium"

    assert text.count("playwright install") == 2
    assert f"{limited} ||\n            {limited}\n" in text
