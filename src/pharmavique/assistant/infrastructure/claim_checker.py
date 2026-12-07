"""Implements `ClaimChecker` with the chat model: a second, separate call that reads the answer
sentence by sentence and, for each one it calls supported, copies the source text that says it;
a sentence only partly supported names its unsupported last clause, which alone is removed.

The check is generic: it does not know any medicine. Its reply is parsed strictly (one verdict for
every numbered sentence); anything else is a failure, and the use case then keeps the answer under
the other guardrails. The verdict decides, with no lookup of the quote afterwards (owner,
2026-12-07); the prompt holds the model to the sources: nothing from its own knowledge, and a
sentence it is unsure of is unsupported.
"""

import asyncio
import json
import re
from collections.abc import Sequence
from typing import Any

from pharmavique.assistant.domain.grounding import (
    IncompleteVerdicts,
    Verdict,
    unsupported_sentences,
)
from pharmavique.assistant.domain.guardrails import split_sentences

# Measured 2026-12-06: after the answer Groq is often rate limited, and the backups took 25 s (a
# slow one cut off by the chain) plus 4 to 10 s; at 20 s the check was skipped on 29 of 38 answers.
TIMEOUT_SECONDS = 60.0
ATTEMPTS = 2  # the whole chain is asked once more when every model broke its reply
# What the tools returned, cut to fit one call of the free plans (about 3,000 to 4,000 tokens).
MAX_SOURCE_CHARS = 12_000
_PROMPT = """You check a drug-information answer against its sources.

SOURCES is everything the lookup tools returned. SENTENCES are the sentences of the answer,
numbered. They may be in another language than the sources: a faithful translation of what a
source states is supported.

Judge only from SOURCES. Never use your own knowledge: a fact that is true but that no source
states is "unsupported". When unsure whether a source states it, answer "unsupported".

Give every sentence one verdict:
- "supported": a source states it. Add "quote": the shortest text that states it, copied
  character for character from SOURCES, in the source's own language.
- "partly": the sentence joins a supported part and, after a comma, a last part no source
  states. Add "quote" for the supported part, and "remove": that last part, copied character
  for character from the sentence, without the comma before it and the citation marks after it.
- "unsupported": it states a fact (a medicine, product, ingredient or class name, a use, an
  effect, a warning, a number or a date) that no source states.
- "none": it states no fact about a medicine: advice to ask a pharmacist or doctor, an
  emergency instruction, a greeting, a note, or a sentence saying something was not found.

A quote is never text from SENTENCES: copying the sentence back proves nothing. When the sentence
is Arabic and the source is English or JSON, the quote is the English or JSON text. Example:
SOURCES: {"trade_name_en":"LICARB 300MG CAPSULES","ingredients":["LITHIUM CARBONATE"]}
SENTENCE: 1. المادة الفعالة في ليكارب هي كربونات الليثيوم [1].
Right: {"n": 1, "verdict": "supported", "quote": "\\"ingredients\\":[\\"LITHIUM CARBONATE\\"]"}
Wrong: {"n": 1, "verdict": "supported", "quote": "المادة الفعالة في ليكارب هي كربونات الليثيوم"}

Reply with JSON only, one item for every sentence:
{"sentences": [{"n": 1, "verdict": "supported", "quote": "<copied text>"},
               {"n": 2, "verdict": "none"}]}"""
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


def parse_verdicts(reply: str) -> dict[int, Verdict]:
    """The verdict of each sentence number in the reply."""
    match = _JSON.search(reply)
    if match is None:
        raise ClaimCheckError("the claim check did not answer JSON")
    try:
        body = json.loads(match.group(0))
    except ValueError as error:
        raise ClaimCheckError("the claim check answered broken JSON") from error
    items = body.get("sentences") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise ClaimCheckError("the claim check answered no list")
    verdicts: dict[int, Verdict] = {}
    for item in items:
        number = item.get("n") if isinstance(item, dict) else None
        if not isinstance(number, int) or isinstance(number, bool):
            raise ClaimCheckError("a verdict without a sentence number")
        kind, quote, remove = item.get("verdict"), item.get("quote"), item.get("remove")
        verdicts[number] = Verdict(
            kind.strip().lower() if isinstance(kind, str) else "",
            quote.strip() if isinstance(quote, str) else "",
            remove.strip() if isinstance(remove, str) else "",
        )
    return verdicts


class ModelClaimChecker:
    def __init__(self, model: Any) -> None:
        self._model = model

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        # imported here: the API must start without the model libraries (cold starts)
        from langchain_core.messages import HumanMessage, SystemMessage

        sentences = split_sentences(answer)
        joined = "\n---\n".join(fit_sources(sources, MAX_SOURCE_CHARS))
        numbered = "\n".join(f"{n}. {sentence}" for n, sentence in enumerate(sentences, 1))
        messages = [
            SystemMessage(_PROMPT),
            HumanMessage(f"SOURCES:\n{joined}\n\nSENTENCES:\n{numbered}"),
        ]

        def read(reply: Any) -> list[str]:
            content = reply.content if isinstance(reply.content, str) else ""
            try:
                return unsupported_sentences(sentences, parse_verdicts(content))
            except IncompleteVerdicts as error:
                raise ClaimCheckError(str(error)) from error

        async def ask() -> list[str]:
            # a broken reply moves to the next model in the chain, then the chain is asked once
            # more: measured 2026-12-06, a model that broke its JSON answered clean JSON next time
            for attempt in range(ATTEMPTS):
                try:
                    return read(await self._model.ainvoke(messages, accept=read))
                except ClaimCheckError:
                    if attempt == ATTEMPTS - 1:
                        raise
            raise ClaimCheckError("not reached")

        return await asyncio.wait_for(ask(), TIMEOUT_SECONDS)
