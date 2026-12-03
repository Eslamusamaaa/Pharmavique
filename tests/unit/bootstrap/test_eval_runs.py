"""What both answer evaluations keep of a run, how repeated attempts are counted, and the review
file that takes wrong golden questions out: no database, no model."""

import json
from pathlib import Path

from pharmavique.assistant.application.ports import AgentRun, AnswerTrace, Removal, ToolCall
from pharmavique.bootstrap.eval_runs import (
    TraceCollector,
    excluded,
    read_review,
    summarize_attempts,
    tool_output,
    trace_record,
)

RUN = AgentRun(
    "model text",
    (),
    ("search_drugs",),
    evidence=('{"records": [1]}', '{"records": [2]}'),
    tool_calls=(ToolCall("search_drugs", True, 9, 1, arguments='{"query": "x"}'),),
    model="m",
)
TRACE = AnswerTrace((RUN,), (Removal("numbers", ("Price 1,250 SAR.",)),), ("claim_check",))


def test_the_collector_gives_the_last_trace_once() -> None:
    collector = TraceCollector()
    collector.trace(TRACE)

    assert collector.take() is TRACE
    assert collector.take() is None


def test_a_trace_record_keeps_the_model_text_the_tool_calls_and_the_removals() -> None:
    record = trace_record(TRACE)

    assert record == {
        "runs": [
            {
                "model": "m",
                "text": "model text",
                "tools": [
                    {
                        "name": "search_drugs",
                        "ok": True,
                        "ms": 9,
                        "results": 1,
                        "arguments": {"query": "x"},
                    }
                ],
            }
        ],
        "removed": [{"check": "numbers", "sentences": ["Price 1,250 SAR."]}],
        "skipped": ["claim_check"],
    }
    assert json.dumps(record)


def test_the_tool_output_of_the_last_run_is_cut_to_the_limit_and_shared_fairly() -> None:
    assert tool_output(TRACE, 1000) == '{"records": [1]}\n---\n{"records": [2]}'
    assert tool_output(None, 1000) == ""
    assert len(tool_output(TRACE, 10)) <= 10 + len("\n---\n")


def test_attempts_count_right_answers_and_name_the_cases_that_changed() -> None:
    summary = summarize_attempts(
        {"a": ["yes", "yes", "yes"], "b": ["yes", "no", "partial"], "c": ["no", None, "no"]}
    )

    assert (summary.cases, summary.attempts, summary.right) == (3, 9, 4)
    assert summary.always_right == ["a"]
    assert summary.unstable == ["b"]
    assert summary.never_right == ["c"]  # an attempt the judge could not grade counts as none


def test_the_review_file_takes_a_question_out_in_its_language(tmp_path: Path) -> None:
    path = tmp_path / "review.jsonl"
    path.write_text(
        '{"id": "q1", "language": "ar", "reason": "wrong Arabic word"}\n'
        '{"id": "q2", "language": "both", "reason": "the quote is a brand"}\n',
        encoding="utf-8",
    )
    review = read_review(path)

    assert excluded(review, "q1", "ar")
    assert not excluded(review, "q1", "en")
    assert excluded(review, "q2", "en")
    assert excluded(review, "q2", "ar")
    assert not excluded(review, "q3", "ar")
    assert read_review(tmp_path / "none.jsonl") == {}
