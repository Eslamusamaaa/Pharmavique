"""The model-based claim check sends the sources and the answer, and reads only a JSON list."""

from typing import Any

import pytest

from pharmavique.assistant.infrastructure.claim_checker import (
    MAX_SOURCE_CHARS,
    ClaimCheckError,
    ModelClaimChecker,
    fit_sources,
    parse_unsupported,
)


class Reply:
    def __init__(self, content: str) -> None:
        self.content = content


class Model:
    def __init__(self, content: str) -> None:
        self.content = content
        self.seen: list[Any] = []

    async def ainvoke(self, messages: Any) -> Reply:
        self.seen.append(messages)
        return Reply(self.content)


async def test_the_flagged_sentences_are_returned() -> None:
    model = Model('Here: {"unsupported": ["Drops include Fakedrolol [1]."]}')

    flagged = await ModelClaimChecker(model).unsupported("answer text", ["source one", "two"])

    assert flagged == ["Drops include Fakedrolol [1]."]
    sent = model.seen[0][1].content
    assert "source one" in sent
    assert "two" in sent
    assert "answer text" in sent


@pytest.mark.parametrize("reply", ["no json here", '{"unsupported": "x"}', "{broken"])
def test_anything_but_the_asked_json_is_a_failure(reply: str) -> None:
    with pytest.raises(ClaimCheckError):
        parse_unsupported(reply)


def test_an_empty_list_means_everything_is_supported() -> None:
    assert parse_unsupported('{"unsupported": []}') == []


async def test_a_long_first_source_never_pushes_a_later_one_out_of_the_check() -> None:
    # live 2026-12: a long product list came first and the label text after it was cut off, so
    # every sentence taken from the label was flagged
    model = Model('{"unsupported": []}')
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
