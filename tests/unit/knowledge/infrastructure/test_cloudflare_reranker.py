"""The Cloudflare Workers AI reranker, against a fake HTTP endpoint."""

import json

import httpx
import pytest

from pharmavique.knowledge.infrastructure.cloudflare_reranker import (
    CloudflareReranker,
    RerankError,
)

BASE = "https://api.cloudflare.com/client/v4/accounts/acc/ai/v1"


def reranker(handler: object) -> CloudflareReranker:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]
    return CloudflareReranker(BASE, "secret", client=client)


async def test_each_text_gets_its_score_in_the_order_given_and_the_key_goes_in_the_header() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        ranked = [{"id": 1, "score": 0.9}, {"id": 0, "score": 0.2}]
        return httpx.Response(200, json={"success": True, "result": {"response": ranked}})

    scores = await reranker(handler).scores("fentanyl benzodiazepines", ["a", "b"])

    assert scores == [0.2, 0.9]
    assert seen["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/acc/ai/run/@cf/baai/bge-reranker-base"
    )
    assert seen["auth"] == "Bearer secret"
    assert seen["body"] == {
        "query": "fentanyl benzodiazepines",
        "contexts": [{"text": "a"}, {"text": "b"}],
    }


async def test_a_provider_error_is_a_rerank_error_without_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"errors": [{"message": "daily allowance used up"}]})

    with pytest.raises(RerankError) as raised:
        await reranker(handler).scores("q", ["a"])

    assert "secret" not in str(raised.value)
    assert "429" in str(raised.value)


async def test_an_answer_missing_a_text_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"result": {"response": [{"id": 0, "score": 0.5}]}})

    with pytest.raises(RerankError):
        await reranker(handler).scores("q", ["a", "b"])


async def test_nothing_to_rank_asks_nothing() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no call expected")

    assert await reranker(handler).scores("q", []) == []
