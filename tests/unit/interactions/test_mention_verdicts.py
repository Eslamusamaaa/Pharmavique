"""The language model's answers about label mentions: the committed table and the model adapter."""

import json
from pathlib import Path

import httpx

from pharmavique.interactions.domain.records import MentionVerdict
from pharmavique.interactions.infrastructure.mention_verdicts import (
    GroqMentionJudge,
    parse_verdict,
    read_verdict_table,
    write_verdict_table,
)


def test_the_table_is_written_sorted_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "verdicts.tsv"
    rows = [
        MentionVerdict("ponesimod", "glatiramer", "b" * 16, "no"),
        MentionVerdict("dabigatran", "rifampin", "a" * 16, "yes"),
    ]

    write_verdict_table(path, "groq openai/gpt-oss-120b", rows)
    model, read = read_verdict_table(path)

    assert model == "groq openai/gpt-oss-120b"
    assert read == sorted(rows, key=lambda r: (r.label_key, r.other_key, r.quote_id))


def test_a_missing_table_is_empty(tmp_path: Path) -> None:
    assert read_verdict_table(tmp_path / "none.tsv") == ("", [])


def test_the_answer_is_read_from_its_last_word_and_anything_else_is_unclear() -> None:
    assert parse_verdict("YES") == "yes"
    assert parse_verdict("The answer is: NO.") == "no"
    assert parse_verdict("unclear") == "unclear"
    assert parse_verdict("I cannot tell") == "unclear"
    assert parse_verdict("") == "unclear"


async def test_the_judge_asks_once_with_both_names_and_the_sentence() -> None:
    sent: list[dict[str, object]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "NO"}}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    judge = GroqMentionJudge("key", "openai/gpt-oss-120b", client=client)

    verdict = await judge.judge("ponesimod", "glatiramer", "Start after glatiramer.")

    assert verdict == "no"
    [body] = sent
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["temperature"] == 0
    prompt = str(body["messages"])
    assert "ponesimod" in prompt
    assert "glatiramer" in prompt
    assert "Start after glatiramer." in prompt


async def test_the_judge_waits_and_asks_again_when_rate_limited() -> None:
    answers = iter(
        [
            httpx.Response(429, headers={"retry-after": "0"}),
            httpx.Response(200, json={"choices": [{"message": {"content": "YES"}}]}),
        ]
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: next(answers)))
    judge = GroqMentionJudge("key", "m", client=client)

    assert await judge.judge("a drug", "b drug", "A sentence.") == "yes"
