"""`MedicineIdentifier` with a chat model that calls the registry search as a tool.

The model gets only the text the first stage read (never the image). It decides which lines name
medicines, searches them (several names per call), may correct a misread letter when the search
shows the registry's spelling, and answers JSON. The use case checks that answer against the text
and the search results; this adapter only runs the conversation and parses the reply strictly.
"""

import asyncio
import json
import re
from typing import Any

from pharmavique.recognition.application.ports import CandidateFinder
from pharmavique.recognition.domain.scans import IdentifiedMedicine, ScanKind

MAX_ROUNDS = 4  # model turns with searches before it must answer
MAX_QUERIES = 12  # names searched in one tool call
RESULTS_PER_QUERY = 5
TIMEOUT_SECONDS = 35.0
_WHAT = {
    ScanKind.BOX: "a medicine box or pack (usually one medicine, maybe its leaflet text)",
    ScanKind.SHELF: "a pharmacy shelf (many boxes; list each distinct box once)",
    ScanKind.PRESCRIPTION: "a medical prescription (printed or handwritten)",
}
_PROMPT = """You identify medicines in text that was read from a photo of {what}.
The text may hold misread letters, split or joined words, and lines that are not medicines
(company names, addresses, batch numbers, prices, instructions).

1. Find the lines that name a medicine (a trade name or an active ingredient).
2. Call search_registry with those names (add the strength when it is written) to see how the
   Saudi registry spells them. If a read name is clearly a misreading of a registry name, use the
   registry spelling; otherwise keep the name exactly as read.
3. Answer with JSON only:
{{"medicines": [{{"source_text": "<the line copied exactly from the text>",
  "name": "<registry spelling, or the name as read>", "strength": "<as written, or null>",
  "form": "<tablet, syrup... as written, or null>"}}]}}

Rules: never add a medicine that is not in the text; never read or repeat doses, frequencies,
durations or instructions; {{"medicines": []}} when there is none."""
_JSON = re.compile(r"\{.*\}", re.DOTALL)


class IdentifyError(RuntimeError):
    """The model gave no usable answer (the use case falls back to a plain search)."""


def parse_medicines(reply: str) -> list[IdentifiedMedicine]:
    match = _JSON.search(reply)
    if match is None:
        raise IdentifyError("the identifier did not answer JSON")
    try:
        body = json.loads(match.group(0))
    except ValueError as error:
        raise IdentifyError("the identifier answered broken JSON") from error
    items = body.get("medicines") if isinstance(body, dict) else None
    if not isinstance(items, list):
        raise IdentifyError("the identifier answered no medicine list")
    found = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source, name = _text(item.get("source_text")), _text(item.get("name"))
        if source and name:
            strength, form = _text(item.get("strength")), _text(item.get("form"))
            found.append(IdentifiedMedicine(source, name, strength, form))
    return found


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip() and value.strip().lower() != "null":
        return value.strip()
    return None


class LlmMedicineIdentifier:
    def __init__(self, model: Any, timeout: float = TIMEOUT_SECONDS) -> None:
        self._model = model
        self._timeout = timeout

    async def identify(
        self, text: str, kind: ScanKind, search: CandidateFinder
    ) -> list[IdentifiedMedicine]:
        async with asyncio.timeout(self._timeout):
            return await self._run(text, kind, search)

    async def _run(
        self, text: str, kind: ScanKind, search: CandidateFinder
    ) -> list[IdentifiedMedicine]:
        # imported here: the API must start without the model libraries (cold starts)
        from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
        from langchain_core.tools import tool

        @tool
        async def search_registry(names: list[str]) -> str:
            """Look medicine names up in the Saudi drug registry. Give every name to check at
            once (with its strength when written). Returns the closest registered products for
            each name with a 0-1 name score."""
            answer: dict[str, list[dict[str, Any]]] = {}
            for name in [n for n in names if isinstance(n, str) and n.strip()][:MAX_QUERIES]:
                found = await search.find(name, RESULTS_PER_QUERY)
                answer[name] = [
                    {
                        "trade_name_en": c.trade_name_en,
                        "trade_name_ar": c.trade_name_ar,
                        "score": round(c.score, 2),
                    }
                    for c in found
                ]
            return json.dumps(answer, ensure_ascii=False)

        model = self._model.bind_tools([search_registry])
        messages: list[Any] = [
            SystemMessage(_PROMPT.format(what=_WHAT[kind])),
            HumanMessage(f"TEXT READ FROM THE PHOTO:\n{text}"),
        ]
        for _ in range(MAX_ROUNDS):
            reply = await model.ainvoke(messages)
            messages.append(reply)
            calls = getattr(reply, "tool_calls", None) or []
            if not calls:
                content = reply.content if isinstance(reply.content, str) else ""
                return parse_medicines(content)
            for call in calls:
                output = await search_registry.ainvoke(call["args"])
                messages.append(ToolMessage(str(output), tool_call_id=call["id"]))
        messages.append(HumanMessage("Answer now with the JSON only."))
        # without tools: a model still searching could otherwise call one more instead of answering
        final = await self._model.ainvoke(messages)
        return parse_medicines(final.content if isinstance(final.content, str) else "")
