"""`MedicineIdentifier` with a chat model that calls the registry search as a tool.

The model gets only the text the first stage read (never the image). It decides which lines name
medicines, searches them when it is not sure (several names per call), and answers JSON with the
names as read. The use case checks that answer against the text; this adapter only runs the
conversation and parses the reply strictly.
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
2. Call search_registry with those names (add the strength when it is written) to see whether the
   Saudi registry has such a medicine. Its results are only the closest names it has, and they may
   be other medicines.
3. Answer with JSON only:
{{"medicines": [{{"source_text": "<the line copied exactly from the text>",
  "name": "<the name exactly as read>", "strength": "<as written, or null>",
  "form": "<tablet, syrup... as written, or null>"}}]}}

Rules: never add a medicine that is not in the text; never correct a name or replace it with one
from the registry, even when it looks misread: a person does that; never read or repeat doses,
frequencies, durations or instructions; {{"medicines": []}} when there is none."""
# Told for a box only: its strength and form were given to the ingredient, on a line that the app
# does not show, and the line of the trade name lacked them (8 of 16 real boxes, 2026-12-24).
_ONE_BOX = """
On a box, the active ingredient printed with a trade name is the same medicine, not another one:
answer the trade name once, with the strength and the form written anywhere on the box."""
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
        from langchain_core.messages import HumanMessage, SystemMessage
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

        # the shared tool loop (assistant speed plan D1): same rounds and last word as before
        from pharmavique.foundation.agent_loop import final_text, run_tool_loop

        rule = _ONE_BOX if kind is ScanKind.BOX else ""
        messages = await run_tool_loop(
            self._model,
            [search_registry],
            [HumanMessage(f"TEXT READ FROM THE PHOTO:\n{text}")],
            prompt=(SystemMessage(_PROMPT.format(what=_WHAT[kind]) + rule),),
            max_rounds=MAX_ROUNDS,
            last_word="Answer now with the JSON only.",
            recursion_limit=4 * MAX_ROUNDS + 4,
        )
        return parse_medicines(final_text(messages))
