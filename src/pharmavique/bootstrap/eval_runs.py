"""What the two answer evaluations (`rag-eval-answers`, `facts-eval-answers`) share.

- The trace of each answer (ADR-027): the model's own text, every tool call with its arguments,
  what each check after the model removed and which check could not run. A right fact lost on
  the way is then named, not guessed.
- Repeated attempts: the same question does not always get the same answer (Xofigo, 2026-12-03),
  so each is asked several times and the cases whose verdict changes are listed.
- The review file: golden questions a person marked as wrong, taken out in their language.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pharmavique.assistant.application.ports import AnswerTrace
from pharmavique.assistant.infrastructure.claim_checker import fit_sources

LANGUAGES = ("en", "ar")


class TraceCollector:
    """Implements `AnswerTracer`: keeps the trace of the question just asked."""

    def __init__(self) -> None:
        self._last: AnswerTrace | None = None

    def trace(self, trace: AnswerTrace) -> None:
        self._last = trace

    def take(self) -> AnswerTrace | None:
        last, self._last = self._last, None
        return last


def _arguments(text: str) -> Any:
    try:
        return json.loads(text) if text else {}
    except ValueError:
        return text


def trace_record(trace: AnswerTrace | None) -> dict[str, Any]:
    """The trace as JSON values, without the tool outputs (see `tool_output`)."""
    if trace is None:
        return {}
    return {
        "runs": [
            {
                "model": run.model,
                "text": run.text,
                "tools": [
                    {
                        "name": call.name,
                        "ok": call.ok,
                        "ms": call.duration_ms,
                        "results": call.results,
                        "arguments": _arguments(call.arguments),
                    }
                    for call in run.tool_calls
                ],
            }
            for run in trace.runs
        ],
        "removed": [
            {"check": removal.check, "sentences": list(removal.sentences)}
            for removal in trace.removals
        ],
        "skipped": list(trace.skipped),
    }


def tool_output(trace: AnswerTrace | None, limit: int) -> str:
    """Everything the tools returned in the run that made the answer, each output cut to a fair
    share of `limit` characters."""
    if trace is None or not trace.runs:
        return ""
    return "\n---\n".join(fit_sources(trace.runs[-1].evidence, limit))


@dataclass(frozen=True, slots=True)
class AttemptSummary:
    cases: int
    attempts: int
    right: int  # attempts judged right
    always_right: list[str] = field(default_factory=list)
    never_right: list[str] = field(default_factory=list)
    unstable: list[str] = field(default_factory=list)  # judged differently from one try to another


def summarize_attempts(verdicts: Mapping[str, Sequence[str | None]]) -> AttemptSummary:
    """`verdicts`: per case, the judge's verdict of each attempt ("yes", "partial", "no", or None
    when it could not grade)."""
    always, never, unstable = [], [], []
    for case, tries in verdicts.items():
        graded = [verdict for verdict in tries if verdict is not None]
        if graded and all(verdict == "yes" for verdict in tries):
            always.append(case)
        if "yes" not in graded:
            never.append(case)
        if len(set(graded)) > 1:
            unstable.append(case)
    return AttemptSummary(
        cases=len(verdicts),
        attempts=sum(len(tries) for tries in verdicts.values()),
        right=sum(verdict == "yes" for tries in verdicts.values() for verdict in tries),
        always_right=always,
        never_right=never,
        unstable=unstable,
    )


def attempt_lines(summary: AttemptSummary) -> list[str]:
    """The report lines of `summary`."""

    def share(part: int, whole: int) -> str:
        return f"{part}/{whole} ({part / whole:.0%})" if whole else "0/0"

    return [
        f"- attempts judged right: {share(summary.right, summary.attempts)}",
        f"- cases right every time: {share(len(summary.always_right), summary.cases)}",
        f"- cases never right: {share(len(summary.never_right), summary.cases)}"
        + (f": {', '.join(summary.never_right)}" if summary.never_right else ""),
        f"- cases judged differently between attempts: {len(summary.unstable)}"
        + (f": {', '.join(summary.unstable)}" if summary.unstable else ""),
    ]


def read_review(path: Path) -> dict[str, set[str]]:
    """The golden questions a person marked as wrong: id to the languages it is wrong in. One JSON
    line each: {"id", "language": "en" | "ar" | "both", "reason"}."""
    if not path.is_file():
        return {}
    review: dict[str, set[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            languages = LANGUAGES if row["language"] == "both" else (row["language"],)
            review.setdefault(row["id"], set()).update(languages)
    return review


def excluded(review: Mapping[str, set[str]], case_id: str, language: str) -> bool:
    return language in review.get(case_id, set())
