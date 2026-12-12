"""`Embedder` over an OpenAI-compatible `/embeddings` endpoint (OpenRouter by default, ADR-005/006).

Base URL, model, key and dimensions come from settings. The key is sent only to that endpoint and
never logged. Vectors of the wrong size are refused, because the column holds one size only.
"""

import hashlib
from collections import OrderedDict
from collections.abc import Sequence

import httpx

from pharmavique.foundation.http.client import async_client
from pharmavique.knowledge.application.ports import Embedder


class EmbeddingError(RuntimeError):
    pass


class OpenAICompatibleEmbedder:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        dimensions: int,
        client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
        *,
        api_model: str | None = None,
        send_dimensions: bool = True,
    ) -> None:
        """`model` is the label stored with the vectors; `api_model` is the id the provider wants,
        when it differs (the same bge-m3 is `baai/bge-m3` and `@cf/baai/bge-m3`)."""
        self._url = base_url.rstrip("/") + "/embeddings"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._model = model
        self._api_model = api_model or model
        self._send_dimensions = send_dimensions
        self._dimensions = dimensions
        self._client = client or async_client(timeout=timeout)

    @property
    def model(self) -> str:
        return self._model

    @property
    def url(self) -> str:
        return self._url

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        payload: dict[str, object] = {"model": self._api_model, "input": list(texts)}
        if self._send_dimensions:
            payload["dimensions"] = self._dimensions
        response = await self._client.post(self._url, json=payload, headers=self._headers)
        if response.status_code != 200:
            raise EmbeddingError(f"embedding provider answered HTTP {response.status_code}")
        data = sorted(response.json().get("data", []), key=lambda item: item.get("index", 0))
        vectors = [list(map(float, item["embedding"])) for item in data]
        if len(vectors) != len(texts):
            raise EmbeddingError(f"asked for {len(texts)} vectors, got {len(vectors)}")
        for vector in vectors:
            if len(vector) != self._dimensions:
                raise EmbeddingError(
                    f"model {self._model} returned {len(vector)} dimensions, "
                    f"expected {self._dimensions}"
                )
        return vectors


class FallbackEmbedder:
    """The same model at several providers, tried in order (bge-m3 on Cloudflare, then on
    OpenRouter: identical vectors, so the stored label stays one). Any failure of one provider
    moves the texts to the next; only when all fail is the last error raised."""

    def __init__(self, embedders: Sequence[OpenAICompatibleEmbedder]) -> None:
        if not embedders:
            raise ValueError("at least one embedder is needed")
        if len({e.model for e in embedders}) != 1:
            raise ValueError("backups must store vectors under the same model label")
        self._embedders = list(embedders)

    @property
    def model(self) -> str:
        return self._embedders[0].model

    @property
    def url(self) -> str:
        return self._embedders[0].url

    @property
    def embedders(self) -> tuple[OpenAICompatibleEmbedder, ...]:
        """Each provider, in order (for a health check of every one)."""
        return tuple(self._embedders)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        for embedder in self._embedders[:-1]:
            try:
                return await embedder.embed(texts)
            except Exception:  # noqa: S112 - any failure of this provider: the next one is asked
                continue
        return await self._embedders[-1].embed(texts)


class RememberingEmbedder:
    """Implements `Embedder` for searches: keeps the vectors of the last `size` texts in this
    process, so a repeated question or a retried search does not ask the provider again (RAG 3).
    Keyed by the model and a hash of the text; the text itself is not kept. Not for the chunk
    embedding job, whose texts never repeat."""

    def __init__(self, inner: Embedder, size: int = 256) -> None:
        self._inner = inner
        self._size = size
        self._vectors: OrderedDict[str, list[float]] = OrderedDict()

    @property
    def model(self) -> str:
        return self._inner.model

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self._inner.model}\x1f{text}".encode()).hexdigest()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        keys = [self._key(text) for text in texts]
        missing = [
            (key, text) for key, text in zip(keys, texts, strict=True) if key not in self._vectors
        ]
        if missing:
            fresh = await self._inner.embed([text for _, text in missing])
            for (key, _), vector in zip(missing, fresh, strict=True):
                self._vectors[key] = vector
        found = []
        for key in keys:
            self._vectors.move_to_end(key)
            found.append(self._vectors[key])
        while len(self._vectors) > self._size:
            self._vectors.popitem(last=False)
        return found
