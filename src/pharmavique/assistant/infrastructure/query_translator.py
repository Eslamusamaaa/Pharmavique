"""`QueryTranslator` with a small chat model (RAG 5, speed plan D17).

The document tool tells the model to search in English, and the evaluation measured what happens
when it does not: an Arabic search finds the right passage in the first six for 70% of questions
against 91% with English words (2026-12-07). When the model writes Arabic anyway, this turns the
words into English search words. Only search words come back; anything else is refused.
"""

import asyncio
import re
from typing import Any

TIMEOUT_SECONDS = 6.0
MAX_WORDS = 200  # characters
_PROMPT = (
    "Turn this medical search into short English search words for drug labels and safety "
    "letters: medicine and active ingredient names in English, and medical terms. Answer with the "
    "search words only, on one line, nothing else.\n\nSEARCH: {text}"
)
# search words: Latin letters, digits, spaces and a little punctuation, nothing else
_WORDS = re.compile(r"^[A-Za-z0-9 ,.()/+\-']+$")


class ModelQueryTranslator:
    def __init__(self, model: Any, timeout: float = TIMEOUT_SECONDS) -> None:
        self._model = model
        self._timeout = timeout

    async def english(self, text: str) -> str | None:
        async with asyncio.timeout(self._timeout):
            reply = await self._model.ainvoke(_PROMPT.format(text=text[:MAX_WORDS]))
        content = reply.content if isinstance(reply.content, str) else ""
        line = " ".join(content.strip().splitlines()[0].split()) if content.strip() else ""
        line = line.strip("\"'` ")
        if not line or len(line) > MAX_WORDS or not _WORDS.match(line):
            return None
        return line
