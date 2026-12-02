"""Drug-label interaction text from openFDA (the public label API of the US FDA).

openFDA serves the structured drug labels published on DailyMed. We take the "drug interactions"
section and the safety and use sections of one label per ingredient (the most complete
single-ingredient label), with the label's DailyMed page as the source, so the assistant can quote
it with a citation. The text is a US label: it says what that label says, not what is registered in
Saudi Arabia. Dosing sections are never kept.
"""

import asyncio
import re
from collections.abc import Iterable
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


# Words that name the salt, ester or hydration of a drug, not the drug itself.
_SALT_WORDS = frozenset(
    {
        "hydrochloride", "dihydrochloride", "hcl", "hbr", "besilate", "besylate", "sodium",
        "disodium", "potassium", "calcium", "magnesium", "chloride", "sulfate", "sulphate",
        "maleate", "tartrate", "bitartrate", "fumarate", "succinate", "mesylate", "mesilate",
        "acetate", "diacetate", "phosphate", "diphosphate", "citrate", "bromide", "hydrobromide",
        "nitrate", "hydrate", "monohydrate", "dihydrate", "hemihydrate", "trihydrate",
        "pentahydrate", "sesquihydrate", "anhydrous", "hydrated", "valerate", "propionate",
        "dipropionate", "tosylate", "tosilate", "lactate", "gluconate", "oxalate", "medoxomil",
        "kamedoxomil", "cilexetil", "axetil", "furoate", "etexilate", "proxetil", "pivoxil",
        "hexetil", "arginine", "erbumine", "diethylamine", "tromethamine", "meglumine",
        "dimesilate", "dimesylate", "hyclate", "pamoate", "xinafoate", "malate", "mandelate",
        "decanoate", "cypionate", "enanthate", "polacrilex", "mofetil", "benzoate", "lactobionate",
        "estolate", "stearate", "ethylsuccinate", "palmitate",
    }
)  # fmt: skip
# Left alone after the salt words go, one of these is no drug ("sodium chloride" stays whole).
_BARE_ANIONS = frozenset(
    {
        "chloride", "bromide", "iodide", "nitrate", "phosphate", "sulfate", "sulphate", "acetate",
        "citrate", "lactate", "gluconate", "carbonate", "oxide", "hydroxide", "bicarbonate",
        "benzoate",
    }
)  # fmt: skip
# Words of a label name that say the form, route or strength, not the ingredient.
_FORM_WORDS = frozenset(
    {
        "tablet", "tablets", "capsule", "capsules", "injection", "injectable", "for", "ophthalmic",
        "otic", "solution", "topical", "ointment", "cream", "suppository", "suppositories",
        "inhalation", "inhaler", "gel", "oral", "orally", "rinse", "nasal", "spray", "concentrate",
        "human", "usp", "extended", "release", "delayed", "film", "coated", "suspension", "powder",
        "lotion", "drops", "emulsion", "liquid", "syrup", "chewable", "disintegrating", "vaginal",
        "rectal", "transdermal", "patch", "lozenge", "lozenges", "granules", "elixir", "aerosol",
        "foam", "shampoo", "sterile", "intravenous", "subcutaneous", "intramuscular", "odt", "er",
        "xr", "sr", "dr", "kit", "recombinant", "mg", "mcg", "ml", "iu", "unit", "units",
    }
)  # fmt: skip
# A metal named alone stands for several of its salts (zinc oxide is a skin cream, zinc gluconate a
# lozenge): no one salt's label speaks for all of them.
_METALS = frozenset(
    {
        "calcium", "zinc", "magnesium", "iron", "manganese", "potassium", "sodium", "copper",
        "selenium",
    }
)  # fmt: skip
_COMBINATION_MARKS = (" and ", ",", "/", " with ", "+", " - ", ";")
# The four-letter suffix the FDA adds to a biologic's name ("ZORVAMAB-ABCD").
_BIOLOGIC_SUFFIX = re.compile(r"(?<=[a-z])-[a-z]{4}(?=\s|\)|$)")
_HOMEOPATHIC = re.compile(r"hom(?:o?e)?opathic|\bHPUS\b", re.IGNORECASE)  # "HOMOPATHIC" is seen too
# A homeopathic dilution in the active ingredient line: "Zorvine 6X", "30C".
_POTENCY = re.compile(r"\b\d+ ?[XC]\b")
# Label fields besides the kept sections that can say a product is homeopathic.
_HOMEOPATHY_FIELDS = (
    "active_ingredient",
    "description",
    "spl_unclassified_section",
    "package_label_principal_display_panel",
    "drug_interactions",
    *EXTRA_SECTIONS,
)


def _words(name: str) -> list[str]:
    lowered = _BIOLOGIC_SUFFIX.sub(" ", name.lower())
    words = re.sub(r"[^a-z]+", " ", lowered).split()
    if words[:1] in (["l"], ["dl"]):  # L-LYSINE is lysine
        words = words[1:]
    return [word for word in words if word not in _FORM_WORDS]


def _core(words: list[str], salts: frozenset[str]) -> frozenset[str]:
    kept = [word for word in words if word not in salts]
    if not kept or (len(kept) == 1 and kept[0] in _BARE_ANIONS):
        return frozenset(words)
    return frozenset(kept)


def is_label_of(generic_name: str, wanted: str) -> bool:
    """A one-ingredient label of the wanted ingredient: its whole name, once the salt, form and
    strength words are set aside, is the ingredient. Any other word is another ingredient (2026-12:
    comparing the first word only gave "olmesartan" the label of a combination product)."""
    if any(mark in generic_name.lower() for mark in _COMBINATION_MARKS):
        return False
    wanted_words = _words(wanted)
    if len(wanted_words) == 1 and wanted_words[0] in _METALS:
        return _words(generic_name) == wanted_words
    core = _core(wanted_words, _SALT_WORDS)
    # a salt word the ingredient itself is named by ("arginine") is not set aside on the label
    return _core(_words(generic_name), _SALT_WORDS - core) == core


def is_homeopathic(texts: Iterable[str]) -> bool:
    """A homeopathic product's label says nothing about the ingredient as a medicine."""
    return any(_HOMEOPATHIC.search(text) for text in texts)


def _is_homeopathic_result(result: dict[str, Any]) -> bool:
    texts = [str(part) for field in _HOMEOPATHY_FIELDS for part in result.get(field) or []]
    potencies = (str(part) for part in result.get("active_ingredient") or [])
    return is_homeopathic(texts) or any(_POTENCY.search(text) for text in potencies)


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

    With `wanted`, only a one-ingredient label of that drug counts (never a combination or a
    homeopathic product).
    """
    best: LabelInteractions | None = None
    best_count = 0
    for result in payload.get("results") or []:
        set_id = result.get("set_id")
        if not set_id:
            continue
        names = (result.get("openfda") or {}).get("generic_name") or [""]
        if wanted is not None and (
            not is_label_of(str(names[0]), wanted) or _is_homeopathic_result(result)
        ):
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


PAGE = 25
PAGES = 4  # combination products can fill the first pages of a common ingredient


def _spellings(name: str) -> list[str]:
    """The name, then its US spelling when it is one word with the French "-ine" ending."""
    if " " not in name and name.endswith("ine"):
        return [name, name[:-1]]
    return [name]


class OpenFdaLabels:
    """One request at a time, a pause between requests, a plain user agent."""

    def __init__(self, client: httpx.AsyncClient, delay: float = 0.6) -> None:
        self._client = client
        self._delay = delay

    async def interactions_for(self, generic_name: str) -> LabelInteractions | None:
        for spelling in _spellings(generic_name):
            found, known = await self._search(spelling)
            if found is not None or known:
                return found
        return None

    async def _search(self, name: str) -> tuple[LabelInteractions | None, bool]:
        """The label of `name`, and whether openFDA knows the name at all."""
        words = " AND ".join(name.split())
        for page in range(PAGES):
            response = await self._client.get(
                LABEL_URL,
                params={
                    "search": f"openfda.generic_name:({words})",
                    "limit": PAGE,
                    "skip": page * PAGE,
                },
            )
            await asyncio.sleep(self._delay)
            if response.status_code == 404:
                return None, page > 0  # openFDA answers 404 when nothing (more) matches
            response.raise_for_status()
            payload = response.json()
            found = parse_label(payload, wanted=name)
            if found is not None or len(payload.get("results") or []) < PAGE:
                return found, True
        return None, True
