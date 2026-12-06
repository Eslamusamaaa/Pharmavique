"""`interactions-judge-mentions` keeps every answer as it comes: a stopped run loses nothing.

2026-12-06: a run was stopped at 300 of 375 sentences after two hours and had saved none.
"""

import contextlib

from pharmavique.bootstrap.mentions_cli import judge_new
from pharmavique.interactions.domain.records import LabelMention, MentionVerdict

Key = tuple[str, str, str]


class StopsAfter:
    def __init__(self, answers: int) -> None:
        self.left = answers

    async def judge(self, label_drug: str, other_drug: str, quote: str) -> str:
        if self.left == 0:
            raise RuntimeError("the model stayed rate limited")
        self.left -= 1
        return "no"


async def test_each_answer_is_saved_before_the_next_question() -> None:
    mentions = {
        (f"drug{i}", "other", f"q{i}"): LabelMention(f"drug{i}", "other", f"Sentence {i}.", "ref")
        for i in range(4)
    }
    saved: list[int] = []
    judged: dict[Key, MentionVerdict] = {}

    with contextlib.suppress(RuntimeError):
        await judge_new(
            list(mentions), mentions, judged, StopsAfter(2), lambda: saved.append(len(judged))
        )

    assert saved == [1, 2]
    assert [v.verdict for v in judged.values()] == ["no", "no"]
