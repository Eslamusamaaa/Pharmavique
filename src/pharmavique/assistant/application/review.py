"""The review step after the model (assistant speed plan D4).

Each answer the model writes is read here before it leaves the graph. When it lacks something the
rules need, the model gets one instruction and continues on the same conversation, its tool
results included: nothing is looked up twice. Each instruction is given at most once per question.
This replaces the three runs from zero `ask` used to make and the runner's own extra turns.
"""

from pharmavique.assistant.application.ports import Draft, Review
from pharmavique.assistant.domain.triage import Intent, Triage

# The model ended its turn with no visible text (reasoning models sometimes do).
NUDGE = (
    "Write the final answer to my question now, from the tool results above, "
    "citing each fact with its [n]. If they do not answer it, say it is not in our sources."
)
# It answered without consulting the registry: brand names differ between countries.
VERIFY = (
    "Before answering, look up every medicine named in my question or in our conversation with "
    "search_drugs, then answer from what the registry returns. Never identify a medicine from "
    "memory: brand names in Saudi Arabia can differ from other countries."
)
# It answered a need without a page or a leaflet (2026-12: asked for an acidity medicine, it named
# a class and its use from memory, citing only registry rows).
SOURCE_FIRST = (
    "You answered without a source that says which active ingredients are used for this. First "
    "call web_search (or search_documents) with short English topic words, for example "
    "'medicines used for <the need>', then search_drugs each active ingredient those results "
    "name. Say what an ingredient is used for only with that result's [n]. If no result names "
    "one, answer from general medical knowledge and say plainly that it is general information "
    "without a source; still never a dose."
)
# What a medicine is for is not in the registry (owner, 2026-12-06: the assistant must still say
# it, from a leaflet or a trusted health page, never from memory).
USE_FIRST = (
    "You answered without a leaflet or a health page. Say what each medicine asked about is used "
    "for: call search_documents with its active ingredient and short English words, for example "
    "'<ingredient> indications and usage'; when no passage says it, call web_search the same way. "
    "Say what it is used for only with that result's [n]. If neither names a use, say that the "
    "sources checked do not state it; never from memory."
)
# It read records and cited none of them (QA 2026-12-06: registry prices with no [n] were labelled
# "general information", and nothing in the answer opened its source).
CITE_FIRST = (
    "Your answer cites none of the tool results you used. Write it again with the number [n] of "
    "the tool result that says each fact right after that fact; leave out any fact that no tool "
    "result says."
)
# Citation kinds that are a leaflet or a page, not a registry row.
FREE_TEXT = frozenset({"document", "web"})


def _read_records(draft: Draft) -> bool:
    return any(call.ok and call.results > 0 for call in draft.tool_calls)


def _wanted(draft: Draft, triage: Triage | None) -> tuple[str, ...]:
    """The instructions this draft calls for, most important first."""
    if not draft.text.strip():
        return (NUDGE,)
    if not draft.tool_calls:
        return (VERIFY,)
    wanted: list[str] = []
    intent = triage.intent if triage is not None else None
    if intent in (Intent.SYMPTOM_TREATMENT, Intent.DRUG_INFO) and not (
        draft.cited_kinds & FREE_TEXT
    ):
        wanted.append(SOURCE_FIRST if intent is Intent.SYMPTOM_TREATMENT else USE_FIRST)
    if not draft.cited_kinds and _read_records(draft):
        wanted.append(CITE_FIRST)
    return tuple(wanted)


def answer_review(triage: Triage | None) -> Review:
    """A review for one question: each instruction once, in order of importance."""
    given: set[str] = set()

    def review(draft: Draft) -> str | None:
        for instruction in _wanted(draft, triage):
            if instruction not in given:
                given.add(instruction)
                return instruction
        return None

    return review
