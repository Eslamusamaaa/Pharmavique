"""Implements `ClaimChecker` with the chat model: a second, separate call that compares an answer
with the text the tools returned and lists the sentences no source supports.

The check is generic: it does not know any medicine. It reads only the sources and the answer, and
its reply is parsed strictly (a JSON list of sentences); anything else is a failure, and the
use case then keeps the answer under the other guardrails.
"""

import asyncio
import json
import re
from collections.abc import Sequence
from typing import Any

TIMEOUT_SECONDS = 20.0
# What the tools returned, cut to fit one call of the free plans (about 3,000 to 4,000 tokens).
MAX_SOURCE_CHARS = 12_000
_PROMPT = """You check a drug-information answer against its sources.

SOURCES is everything the lookup tools returned. ANSWER was written from them, possibly in another
language (a translation of a source sentence is supported). List every sentence of ANSWER that
states a fact no source supports: a medicine, product, ingredient or class name, a use, an effect,
a warning, a number or a date that is not in SOURCES. Advice to ask a pharmacist or doctor, an
emergency instruction, a greeting, and a sentence saying something was not found are always
supported.

Reply with JSON only: {"unsupported": ["<sentence copied exactly from ANSWER>", ...]}
and an empty list when everything is supported."""
_JSON = re.compile(r"\{.*\}", re.DOTALL)


def fit_sources(sources: Sequence[str], limit: int) -> list[str]:
    """Every source cut to a fair share of `limit`: a short one is kept whole and what it leaves
    goes to the longer ones. Cutting the joined text from the front dropped whatever came last:
    live (2026-12) a long product list hid the label text, and every sentence taken from the label
    was flagged as unsupported."""
    kept = list(sources)
    left = limit
    by_length = sorted(range(len(kept)), key=lambda index: len(kept[index]))
    for rank, index in enumerate(by_length):
        share = left // (len(kept) - rank)
        kept[index] = kept[index][:share]
        left -= len(kept[index])
    return kept


class ClaimCheckError(RuntimeError):
    """The check could not give a usable verdict."""


def parse_unsupported(reply: str) -> list[str]:
    match = _JSON.search(reply)
    if match is None:
        raise ClaimCheckError("the claim check did not answer JSON")
    try:
        body = json.loads(match.group(0))
    except ValueError as error:
        raise ClaimCheckError("the claim check answered broken JSON") from error
    items = body.get("unsupported") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise ClaimCheckError("the claim check answered no list")
    return [item.strip() for item in items if isinstance(item, str) and item.strip()]


class ModelClaimChecker:
    def __init__(self, model: Any) -> None:
        self._model = model

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        # imported here: the API must start without the model libraries (cold starts)
        from langchain_core.messages import HumanMessage, SystemMessage

        joined = "\n---\n".join(fit_sources(sources, MAX_SOURCE_CHARS))
        messages = [
            SystemMessage(_PROMPT),
            HumanMessage(f"SOURCES:\n{joined}\n\nANSWER:\n{answer}"),
        ]
        reply = await asyncio.wait_for(self._model.ainvoke(messages), TIMEOUT_SECONDS)
        content = reply.content if isinstance(reply.content, str) else ""
        return parse_unsupported(content)
