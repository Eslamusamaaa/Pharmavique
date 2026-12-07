"""The model-based claim check sends the sources and the numbered sentences, and reads one verdict
per sentence; its verdict alone decides (owner, 2026-12-07: no code checks it afterwards)."""

from typing import Any

import pytest

from pharmavique.assistant.domain.grounding import Verdict
from pharmavique.assistant.infrastructure.claim_checker import (
    MAX_SOURCE_CHARS,
    TIMEOUT_SECONDS,
    ClaimCheckError,
    ModelClaimChecker,
    fit_sources,
    parse_verdicts,
)


class Reply:
    def __init__(self, content: str) -> None:
        self.content = content


class Model:
    def __init__(self, content: str, *later: str) -> None:
        self.contents = [content, *later]
        self.seen: list[Any] = []

    async def ainvoke(self, messages: Any, accept: Any = None) -> Reply:
        self.seen.append(messages)
        reply = Reply(self.contents[min(len(self.seen), len(self.contents)) - 1])
        if accept is not None:
            accept(reply)
        return reply


async def test_the_sentences_the_model_calls_unsupported_are_flagged() -> None:
    model = Model(
        'Here: {"sentences": ['
        '{"n": 1, "verdict": "supported", "quote": "eye drops lower pressure"},'
        '{"n": 2, "verdict": "unsupported"},'
        '{"n": 3, "verdict": "unsupported"},'
        '{"n": 4, "verdict": "none"}]}'
    )
    answer = (
        "Eye drops lower pressure [1]. Drops include Fakedrolol [1]. "
        "They cure it for good [1]. Ask your pharmacist."
    )

    flagged = await ModelClaimChecker(model).unsupported(
        answer, ["eye drops lower pressure", "two"]
    )

    assert flagged == ["Drops include Fakedrolol [1].", "They cure it for good [1]."]
    sent = model.seen[0][1].content
    assert "eye drops lower pressure" in sent
    assert "two" in sent
    assert "1. Eye drops lower pressure [1]." in sent
    assert "4. Ask your pharmacist." in sent


async def test_a_supported_verdict_is_kept_whatever_its_quote() -> None:
    # live 2026-12-06: right answers went because the quote was looked up and not found
    model = Model('{"sentences": [{"n": 1, "verdict": "supported", "quote": "not in a source"}]}')

    assert await ModelClaimChecker(model).unsupported("Takes it with food [1].", ["s"]) == []


def test_the_prompt_forbids_knowledge_from_memory_and_doubt_is_unsupported() -> None:
    from pharmavique.assistant.infrastructure.claim_checker import _PROMPT

    assert "your own knowledge" in _PROMPT
    assert "When unsure" in _PROMPT


@pytest.mark.parametrize(
    "reply",
    [
        "no json here",
        '{"sentences": "x"}',
        "{broken",
        '{"sentences": [{"n": "one", "verdict": "none"}]}',
        '{"sentences": [{"n": 1, "verdict": "none"}]}',  # sentence 2 has no verdict
    ],
)
async def test_anything_but_a_verdict_for_every_sentence_is_a_failure(reply: str) -> None:
    with pytest.raises(ClaimCheckError):
        await ModelClaimChecker(Model(reply)).unsupported("One fact [1]. Another [1].", ["s"])


def test_a_reply_is_read_into_one_verdict_per_sentence_number() -> None:
    verdicts = parse_verdicts(
        '{"sentences": [{"n": 2, "verdict": "Supported", "quote": " q "}, {"n": 1}]}'
    )

    assert verdicts == {2: Verdict("supported", "q"), 1: Verdict("", "")}


def test_a_partly_verdict_is_read_with_the_clause_to_remove() -> None:
    verdicts = parse_verdicts(
        '{"sentences": [{"n": 1, "verdict": "partly", "quote": "q", "remove": " it cures it "}]}'
    )

    assert verdicts == {1: Verdict("partly", "q", remove="it cures it")}


async def test_a_partly_supported_sentence_loses_only_its_last_clause() -> None:
    model = Model(
        '{"sentences": [{"n": 1, "verdict": "partly", "quote": "eye drops lower pressure",'
        ' "remove": "and they cure it for good"}]}'
    )
    answer = "Eye drops lower pressure, and they cure it for good [1]."

    flagged = await ModelClaimChecker(model).unsupported(answer, ["eye drops lower pressure"])

    assert flagged == ["and they cure it for good"]


async def test_a_long_first_source_never_pushes_a_later_one_out_of_the_check() -> None:
    # live 2026-12: a long product list came first and the label text after it was cut off, so
    # every sentence taken from the label was flagged
    model = Model('{"sentences": [{"n": 1, "verdict": "none"}]}')
    sources = ["catalog " * 5000, "label: relieves minor aches and pains", "web " * 3000]

    await ModelClaimChecker(model).unsupported("answer", sources)

    sent = model.seen[0][1].content
    assert "label: relieves minor aches and pains" in sent
    assert "catalog" in sent
    assert "web" in sent
    assert len(sent) <= MAX_SOURCE_CHARS + 500


def test_short_sources_are_kept_whole_and_long_ones_share_the_rest() -> None:
    kept = fit_sources(["a" * 100, "b" * 50_000, "c" * 50_000], 10_100)

    assert kept[0] == "a" * 100
    assert len(kept[1]) == len(kept[2]) == 5_000


async def test_a_broken_reply_is_asked_for_once_more() -> None:
    # measured 2026-12-06: Gemma copied a JSON source into a quote without escaping it; asked
    # again, it answered clean JSON
    model = Model("{broken", '{"sentences": [{"n": 1, "verdict": "none"}]}')

    flagged = await ModelClaimChecker(model).unsupported("Ask your pharmacist.", ["s"])

    assert flagged == []
    assert len(model.seen) == 2


async def test_a_reply_broken_twice_is_a_failure() -> None:
    model = Model("{broken")

    with pytest.raises(ClaimCheckError):
        await ModelClaimChecker(model).unsupported("Ask your pharmacist.", ["s"])
    assert len(model.seen) == 2


def test_the_check_waits_for_the_backup_models() -> None:
    # measured 2026-12-06: with Groq rate limited after the answer, the backups took 25 s (a slow
    # one cut off by the chain) plus 4 to 10 s; 20 s skipped the check on 29 of 38 answers
    assert TIMEOUT_SECONDS >= 60
