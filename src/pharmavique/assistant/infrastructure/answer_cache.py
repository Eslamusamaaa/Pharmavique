"""`AnswerCache` over the shared read cache (ADR-012, assistant speed plan D12).

Answers are stored as JSON under the data version every refresh bumps (`cache-invalidate`), so a
cached answer never outlives the data it cites. The key is what `answer_key` gives: never a user
id. A store that is down computes the answer, as every read-cache user does.
"""

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict
from typing import Any

from pharmavique.assistant.domain.answers import Answer, Citation, Level
from pharmavique.foundation.read_cache import ReadCache

NAMESPACE = "assistant_answer"


def encode(answer: Answer) -> bytes:
    return json.dumps(asdict(answer), ensure_ascii=False).encode()


def decode(raw: bytes) -> Answer:
    data: dict[str, Any] = json.loads(raw)
    return Answer(
        text=data["text"],
        citations=tuple(Citation(**c) for c in data["citations"]),
        level=Level(data["level"]),
        grounded=data["grounded"],
        refused=data["refused"],
        tools_used=tuple(data["tools_used"]),
        general=data["general"],
        urgent=data["urgent"],
        outcome=data["outcome"],
    )


class ReadCacheAnswers:
    def __init__(self, cache: ReadCache) -> None:
        self._cache = cache

    async def fetch(
        self,
        key: Sequence[str],
        compute: Callable[[], Awaitable[Answer]],
        keep: Callable[[Answer], bool],
    ) -> tuple[Answer, bool]:
        made: dict[str, Answer] = {}

        async def computed() -> bytes:
            made["answer"] = await compute()
            return encode(made["answer"])

        raw, cached = await self._cache.fetch(
            NAMESPACE, key, computed, keep=lambda value: keep(decode(value))
        )
        # the answer made here is returned as it is; one from the store (or from another request
        # computing the same key) is read back
        return made.get("answer") or decode(raw), cached
