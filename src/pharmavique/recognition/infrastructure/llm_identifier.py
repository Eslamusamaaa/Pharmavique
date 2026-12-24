"""`MedicineIdentifier` with a chat model that is asked once.

The model gets only the text the first stage read (never the image). It decides which lines name
medicines and answers JSON with the names as read. The use case checks that answer against the text;
this adapter only asks and parses the reply strictly.

It had the registry search as a tool until 2026-12-24, to correct misread names. It may not correct
one any more, so it searched each name only to answer it as read: a second request in every scan.
The first model often failed at it too (23 of 31 requests, calling a tool named "JSON").
"""

import asyncio
import json
import re
from typing import Any

from pharmavique.recognition.domain.scans import IdentifiedMedicine, ScanKind

TIMEOUT_SECONDS = 35.0
_WHAT = {
    ScanKind.BOX: "a medicine box or pack (usually one medicine, maybe its leaflet text)",
    ScanKind.SHELF: "a pharmacy shelf (many boxes; list each distinct box once)",
    ScanKind.PRESCRIPTION: "a medical prescription (printed or handwritten)",
}
_PROMPT = """You identify medicines in text that was read from a photo of {what}.
The text may hold misread letters, split or joined words, and lines that are not medicines
(company names, addresses, batch numbers, prices, instructions).

Find the lines that name a medicine (a trade name or an active ingredient, maybe misread) and
answer with JSON only:
{{"medicines": [{{"source_text": "<the line copied exactly from the text>",
  "name": "<the name exactly as read>", "strength": "<as written, or null>",
  "form": "<tablet, syrup... as written, or null>"}}]}}

Rules: never add a medicine that is not in the text; never correct a name or replace it with one
you know, even when it looks misread: a person does that; never read or repeat doses, frequencies,
durations or instructions; {{"medicines": []}} when there is none."""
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

    async def identify(self, text: str, kind: ScanKind) -> list[IdentifiedMedicine]:
        # imported here: the API must start without the model libraries (cold starts)
        from langchain_core.messages import HumanMessage, SystemMessage

        told = _PROMPT.format(what=_WHAT[kind]) + (_ONE_BOX if kind is ScanKind.BOX else "")
        messages = [SystemMessage(told), HumanMessage(f"TEXT READ FROM THE PHOTO:\n{text}")]
        async with asyncio.timeout(self._timeout):
            reply = await self._model.ainvoke(messages)
        return parse_medicines(reply.content if isinstance(reply.content, str) else "")
