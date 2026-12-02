"""Drug-label interaction text from openFDA (the public label API of the US FDA).

openFDA serves the structured drug labels published on DailyMed. We take the "drug interactions"
section and the safety and use sections of one label per ingredient (the most complete
single-ingredient label), with the label's DailyMed page as the source, so the assistant can quote
it with a citation. The text is a US label: it says what that label says, not what is registered in
Saudi Arabia. Dosing sections are never kept.
"""

import asyncio
from dataclasses import dataclass
from typing import Any

import httpx

LABEL_URL = "https://api.fda.gov/drug/label.json"
DAILYMED_PAGE = "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid="


# Label sections kept besides the interactions, in the order they are read: what the medicine is
# for, its warnings, its side effects, who must not use it, pregnancy and breastfeeding, and what a
# patient is told. Prescription labels (PLR and older formats) and OTC "Drug Facts" labels name
# them differently; both are kept. Dosing and overdose sections are never kept (they hold amounts).
EXTRA_SECTIONS = (
    "indications_and_usage",
    "purpose",
    "boxed_warning",
    "warnings_and_cautions",
    "warnings",
    "precautions",
    "adverse_reactions",
    "contraindications",
    "do_not_use",
    "ask_doctor",
    "ask_doctor_or_pharmacist",
    "stop_use",
    "when_using",
    "pregnancy",
    "pregnancy_or_breast_feeding",
    "nursing_mothers",
    "lactation",
    "information_for_patients",
)


@dataclass(frozen=True, slots=True)
class LabelInteractions:
    generic_name: str
    set_id: str
    effective_time: str | None  # ISO date
    text: str
    source_ref: str
    sections: tuple[tuple[str, str], ...] = ()  # (field name, text) of the extra sections


def _iso(date: str | None) -> str | None:
    if date and len(date) == 8 and date.isdigit():
        return f"{date[:4]}-{date[4:6]}-{date[6:]}"
    return None


def _is_the_wanted_single_drug(generic_name: str, wanted: str) -> bool:
    """A one-ingredient label of the wanted drug: not a combination, same first word."""
    lowered = generic_name.lower()
    if any(mark in lowered for mark in (" and ", ",", "/", " with ", "+")):
        return False
    first = lowered.split()[:1]
    return first == wanted.lower().split()[:1]


def _extra_sections(result: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    found = []
    for name in EXTRA_SECTIONS:
        parts = [str(p).strip() for p in result.get(name) or [] if str(p).strip()]
        if parts:
            found.append((name, "\n\n".join(parts)))
    return tuple(found)


def parse_label(payload: dict[str, Any], wanted: str | None = None) -> LabelInteractions | None:
    """The most complete label of an openFDA answer: the one with the most kept sections (the
    interactions section counts as one); the first wins a tie. A label with none is skipped.

    With `wanted`, only a one-ingredient label of that drug counts (never a combination product).
    """
    best: LabelInteractions | None = None
    best_count = 0
    for result in payload.get("results") or []:
        set_id = result.get("set_id")
        if not set_id:
            continue
        names = (result.get("openfda") or {}).get("generic_name") or [""]
        if wanted is not None and not _is_the_wanted_single_drug(str(names[0]), wanted):
            continue
        interactions = [s for s in result.get("drug_interactions") or [] if str(s).strip()]
        sections = _extra_sections(result)
        count = len(sections) + (1 if interactions else 0)
        if count <= best_count:
            continue
        best_count = count
        best = LabelInteractions(
            generic_name=str(names[0]),
            set_id=str(set_id),
            effective_time=_iso(result.get("effective_time")),
            text="\n\n".join(str(s).strip() for s in interactions),
            source_ref=f"{DAILYMED_PAGE}{set_id}",
            sections=sections,
        )
    return best


class OpenFdaLabels:
    """One request at a time, a pause between requests, a plain user agent."""

    def __init__(self, client: httpx.AsyncClient, delay: float = 0.6) -> None:
        self._client = client
        self._delay = delay

    async def interactions_for(self, generic_name: str) -> LabelInteractions | None:
        words = " AND ".join(generic_name.split())
        response = await self._client.get(
            LABEL_URL,
            params={
                "search": f"openfda.generic_name:({words})",
                "limit": 25,
            },
        )
        await asyncio.sleep(self._delay)
        if response.status_code == 404:
            return None  # openFDA answers 404 when nothing matches
        response.raise_for_status()
        return parse_label(response.json(), wanted=generic_name)
