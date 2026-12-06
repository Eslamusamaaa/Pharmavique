"""A check that removes a sentence keeps the other lines of the answer on their own lines.

QA 2026-12-06: an answer listing three strengths, one per line, came back as one line ("- أوميز 10
ملجم [1] - أوميز 20 ملجم [2] ...") after the use-claim check removed one sentence: the kept
sentences were joined with spaces.
"""

from collections.abc import Callable

import pytest

from pharmavique.assistant.domain.answers import (
    without_rule_breaking_sentences,
    without_unsupported_use_claims,
)
from pharmavique.assistant.domain.triage import without_clearance

LIST = "يتوفر بتركيزين:\n- أوميز 10 ملجم كبسولة [1]\n- أوميز 20 ملجم كبسولة [2]"
TAIL = "ويوجد منه شكل للمستشفى فقط [3]."


@pytest.mark.parametrize(
    ("check", "removed"),
    [
        (without_unsupported_use_claims, "يُستخدم لعلاج الحموضة [1]."),
        (without_rule_breaking_sentences, "خذ كبسولة واحدة يوميًا قبل الفطور."),
        (without_clearance, "الجمع بينهم آمن."),
    ],
)
def test_the_kept_lines_stay_on_their_own_lines(
    check: Callable[[str], str | None], removed: str
) -> None:
    text = f"{LIST}\n{removed}\n{TAIL}"

    kept = check(text)

    assert kept is not None
    assert removed not in kept
    lines = kept.splitlines()
    assert lines[:4] == [*LIST.splitlines(), TAIL]


def test_a_sentence_after_a_full_stop_on_the_next_line_keeps_its_line() -> None:
    text = "أوميز كبسولة [1].\n- يُستخدم لعلاج الحموضة [1].\n- يتوفر 10 و20 ملجم [2]."

    kept = without_unsupported_use_claims(text)

    assert kept is not None
    assert kept.splitlines()[:2] == ["أوميز كبسولة [1].", "- يتوفر 10 و20 ملجم [2]."]
