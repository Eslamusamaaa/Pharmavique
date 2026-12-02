"""`ProductResolver` with a chat model that calls the smart search's tools.

The model gets only what was typed in the search box. It may search registry names in several
spellings, look a need or a foreign brand up on health sites, and search the registry by the active
ingredients those sites name. It answers JSON, read strictly here; the use case then checks every
product against what the tools returned and every "web" product against its source.
"""

import asyncio
import json
import re
from typing import Any

from pharmavique.search.application.ports import SmartTools
from pharmavique.search.domain.smart import Pick, Resolution

MAX_ROUNDS = 5  # model turns with tool calls before it must answer
TIMEOUT_SECONDS = 60.0  # a busy first model hands over to the next in the chain
MAX_SNIPPET = 500  # characters of one web result given to the model
_PROMPT = """You help a person find medicines in the Saudi drug registry (SFDA). They typed the
text below into the search box, and a plain name search found nothing good.

Work out which registered products they mean, using only your tools:
- If the text is or contains a medicine name (maybe misspelt, or a Latin name written in Arabic
  letters, or the other way round), call search_names with several spellings, Arabic and Latin.
- If that name is not registered (no product with a score of 0.8 or more), or the text describes
  a need, a symptom, a use or a kind of medicine, call web_lookup with short topic words in English
  (for example "active ingredient of <brand>" or "medicines used for <need>"). Then call
  products_with_ingredient with the active ingredients the web results name, in English.
Never use your own memory for what a medicine contains or what it is used for: every ingredient
you pass to products_with_ingredient must be written in a web_lookup result. Never put anything
about the person in a web query.

Answer with JSON only:
{"kind": "name" or "need",
 "products": [{"register_number": "...", "why": "name" or "web", "source": <number or null>}],
 "not_in_registry": ["<a medicine name from the text that search_names did not find>"]}
"kind" is "name" when the text names a medicine and "need" when it describes a use, a symptom or a
kind of medicine. not_in_registry holds only medicine names written in the text, never a need.
"name" is only for products search_names returned with a score of 0.8 or more for one of your
spellings (a product whose name only looks like it is another medicine); "web" is for products
products_with_ingredient returned, with the number of the web result that names their active
ingredient. Best first, at most 10 products, one-ingredient products before mixtures. An empty list
when nothing fits. Never give a dose or advice."""
_JSON = re.compile(r"\{.*\}", re.DOTALL)


class ResolveError(RuntimeError):
    """The model gave no usable answer (the search keeps its plain results)."""


def parse_resolution(reply: str) -> Resolution:
    match = _JSON.search(reply)
    if match is None:
        raise ResolveError("the smart search did not answer JSON")
    try:
        body = json.loads(match.group(0))
    except ValueError as error:
        raise ResolveError("the smart search answered broken JSON") from error
    items = body.get("products") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise ResolveError("the smart search answered no product list")
    picks = []
    for item in items:
        if not isinstance(item, dict):
            continue
        number, why, source = item.get("register_number"), item.get("why"), item.get("source")
        if not isinstance(number, str) or not number.strip() or why not in ("name", "web"):
            continue
        picks.append(Pick(number.strip(), why, source if isinstance(source, int) else None))
    missing = body.get("not_in_registry") if body.get("kind") != "need" else None
    names = tuple(
        n.strip() for n in (missing if isinstance(missing, list) else []) if isinstance(n, str)
    )
    return Resolution(tuple(picks), tuple(n for n in names if n))


def _product(fact: Any, score: float | None = None) -> dict[str, Any]:
    shown: dict[str, Any] = {
        "register_number": fact.register_number,
        "trade_name_en": fact.trade_name_en,
        "trade_name_ar": fact.trade_name_ar,
        "ingredients": list(fact.ingredients),
        "form": fact.dosage_form_en,
    }
    if score is not None:
        shown["score"] = round(score, 2)
    return shown


class LlmProductResolver:
    def __init__(self, model: Any, timeout: float = TIMEOUT_SECONDS) -> None:
        self._model = model
        self._timeout = timeout

    async def resolve(self, query: str, tools: SmartTools) -> Resolution:
        async with asyncio.timeout(self._timeout):
            return await self._run(query, tools)

    async def _run(self, query: str, tools: SmartTools) -> Resolution:
        # imported here: the API must start without the model libraries (cold starts)
        from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
        from langchain_core.tools import tool

        @tool
        async def search_names(names: list[str]) -> str:
            """Look medicine names up in the Saudi registry. Give several spellings at once
            (Arabic and Latin). Returns the closest registered products for each, with a 0-1
            name score."""
            found = await tools.search_names(names)
            return json.dumps(
                {name: [_product(f, s) for f, s in hits] for name, hits in found.items()},
                ensure_ascii=False,
            )

        @tool
        async def products_with_ingredient(ingredients: list[str]) -> str:
            """Registered products that contain each active ingredient (English names, as a web
            result wrote them). One-ingredient products come first."""
            found = await tools.products_with_ingredient(ingredients)
            return json.dumps(
                {name: [_product(f) for f in hits] for name, hits in found.items()},
                ensure_ascii=False,
            )

        @tool
        async def web_lookup(query: str) -> str:
            """Search health sites (regulators, health services, drug references) for what a
            medicine contains or which active ingredients are used for a need. Short topic words
            in English; never anything about the person. Results are numbered for citing."""
            pages = await tools.web_lookup(query)
            if not pages:
                return "no web results (or the web search is not available)"
            return json.dumps(
                [
                    {
                        "number": p.number,
                        "title": p.title,
                        "url": p.url,
                        "snippet": p.snippet[:MAX_SNIPPET],
                    }
                    for p in pages
                ],
                ensure_ascii=False,
            )

        available = {t.name: t for t in (search_names, products_with_ingredient, web_lookup)}
        model = self._model.bind_tools(list(available.values()))
        messages: list[Any] = [
            SystemMessage(_PROMPT),
            HumanMessage(f"TYPED IN THE SEARCH BOX:\n{query}"),
        ]
        for _ in range(MAX_ROUNDS):
            reply = await model.ainvoke(messages)
            messages.append(reply)
            calls = getattr(reply, "tool_calls", None) or []
            if not calls:
                return parse_resolution(reply.content if isinstance(reply.content, str) else "")
            for call in calls:
                chosen = available.get(call["name"])
                output = (
                    await chosen.ainvoke(call["args"])
                    if chosen is not None
                    else f"unknown tool {call['name']}"
                )
                messages.append(ToolMessage(str(output), tool_call_id=call["id"]))
        messages.append(HumanMessage("Answer now with the JSON only."))
        # without tools: a model still searching could otherwise call one more instead of answering
        final = await self._model.ainvoke(messages)
        return parse_resolution(final.content if isinstance(final.content, str) else "")
