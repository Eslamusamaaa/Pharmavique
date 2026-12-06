"""`Reranker` over Cloudflare Workers AI's bge-reranker-base (evaluation 2026-12-06).

The same account and token as the bge-m3 embeddings. Free up to the account's daily Workers AI
allowance (10,000 neurons, shared with the embeddings and the Gemma backup model; the reranker uses
283 per million input tokens, about 2 for one question); past it the call fails and retrieval keeps
its own order. The model reads English, so it is given the assistant's English search words. The
key is sent only to Cloudflare and never logged.
"""

from collections.abc import Sequence

import httpx

from pharmavique.foundation.http.client import async_client

MODEL = "@cf/baai/bge-reranker-base"


class RerankError(RuntimeError):
    pass


class CloudflareReranker:
    def __init__(
        self,
        base_url: str,
        api_token: str,
        model: str = MODEL,
        client: httpx.AsyncClient | None = None,
        timeout: float = 5.0,
    ) -> None:
        """`base_url` is the account's OpenAI-compatible Workers AI address (`.../ai/v1`), as for
        the embeddings; the reranker is run at `.../ai/run/<model>`."""
        account = base_url.rstrip("/").removesuffix("/v1")
        self._url = f"{account}/run/{model}"
        self._headers = {"Authorization": f"Bearer {api_token}"}
        self._client = client or async_client(timeout=timeout)

    @property
    def url(self) -> str:
        return self._url

    async def scores(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        payload = {"query": query, "contexts": [{"text": text} for text in texts]}
        response = await self._client.post(self._url, json=payload, headers=self._headers)
        if response.status_code != 200:
            raise RerankError(f"reranker answered HTTP {response.status_code}")
        ranked = response.json().get("result", {}).get("response", [])
        by_index = {int(item["id"]): float(item["score"]) for item in ranked}
        if set(by_index) != set(range(len(texts))):
            raise RerankError(f"asked for {len(texts)} scores, got {len(by_index)}")
        return [by_index[index] for index in range(len(texts))]
