"""Ports of the assistant (ADR-005, ADR-007): the agent runner, the facts its tools read, the
injection detector and the observer.

The agent framework (LangGraph) lives only in `infrastructure`. Tools read other contexts through
`DrugFacts`, which the composition root implements over their published contracts.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pharmavique.assistant.domain.answers import Answer, Citation, Level
from pharmavique.assistant.domain.conversation import Turn


class AssistantBusy(Exception):
    """The model provider refused the call for now (rate limit): the app should retry shortly."""


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    ok: bool
    duration_ms: int
    results: int  # records returned (0 on error)
    # the arguments the model passed, as JSON: for an `AnswerTrace` only, never for the observer
    # (a query may hold what a person wrote about their health)
    arguments: str = ""
    # ids of the document chunks this call returned: opaque hashes, safe for the observer (RAG 8)
    chunk_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Draft:
    """An answer the model just wrote, before any check: what the review step reads."""

    text: str
    cited_kinds: frozenset[str]  # the kinds of the records its [n] point at
    tool_calls: tuple[ToolCall, ...]


# Reads a draft; an instruction sends the same conversation back to the model (speed plan D4).
Review = Callable[[Draft], str | None]


@dataclass(frozen=True, slots=True)
class Step:
    """One step of an answer the app shows while it waits (speed plan D9). `kind` is a tool name
    or "checking"; `detail` is what was looked up, in the person's own words, or empty. Shown to
    the person who asked, never logged."""

    kind: str
    detail: str = ""


Progress = Callable[[Step], None]


@dataclass(frozen=True, slots=True)
class AgentRun:
    text: str
    citations: tuple[Citation, ...]  # the records the answer cites
    tools_used: tuple[str, ...]
    evidence: tuple[str, ...] = ()  # everything the tools returned in this run, as text
    # only the records the answer cites, numbered as the answer reads; the claim check reads these
    # (assistant speed plan D5), or all the evidence when the answer cites nothing
    cited_evidence: tuple[str, ...] = ()
    tool_calls: tuple[ToolCall, ...] = ()
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


class AgentRunner(Protocol):
    async def run(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        *,
        spoken: bool = False,
        history: Sequence[Turn] = (),
        guidance: str = "",
        review: Review | None = None,
        progress: Progress | None = None,
    ) -> AgentRun:
        """`history`: earlier turns of this conversation, already cleaned. `guidance`: the
        instruction for this kind of question, from the triage (added to the system prompt).
        `review`: called on every answer the model writes; an instruction it returns is given to
        the model on the same conversation. `progress`: told each step as it starts."""
        ...


class ClaimChecker(Protocol):
    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        """The sentences of `answer` that state something none of `sources` says (a name, a use,
        an effect, a number), quoted as written. Raises when the check could not run."""
        ...


class DrugFacts(Protocol):
    """Read-only facts for the tools, as plain JSON-ready values with their sources."""

    async def search_drugs(self, query: str, limit: int) -> list[dict[str, Any]]: ...

    async def drug_details(self, register_number: str) -> dict[str, Any] | None: ...

    async def same_ingredient(self, register_number: str, limit: int) -> list[dict[str, Any]]: ...

    async def documents(
        self,
        query: str,
        register_numbers: Sequence[str],
        limit: int,
        question: str = "",
        source: str = "",
    ) -> list[dict[str, Any]]:
        """Passages for `query` (English search words: the documents are English) and for
        `question`, the user's own words in any language. `source`: "sfda" (SFDA's lists only),
        "us_labels" (US labels only) or "" (all). Each record carries `trust` and `fetched_at`."""
        ...

    async def documents_naming(self, name: str, limit: int) -> list[dict[str, Any]]:
        """Passages that name the medicine `name` as written (its brand part)."""
        ...

    async def contraindications(self, register_number: str) -> list[dict[str, Any]]:
        """Conditions the product's ingredients are recorded as contraindicated with (source and
        label text each), then one `coverage` record: a missing record is never a clearance."""
        ...

    async def shortage(self, register_number: str) -> list[dict[str, Any]]:
        """What SFDA's shortage lists record for this product (rows that name its brand, strength
        and form), then one `coverage` record with the status: `listed_in_shortage`, `resolved` or
        `not_listed`. It is SFDA's list, never a stock claim for a pharmacy."""
        ...

    async def check_interactions(self, register_numbers: Sequence[str]) -> list[dict[str, Any]]:
        """Recorded interactions and duplicated ingredients among these products, each with its
        source, then one `coverage` record naming the ingredients the source cannot judge."""
        ...


class AnswerCache(Protocol):
    """Finished answers to repeated questions (assistant speed plan D12), shared by every API
    instance. The key never holds a user id; the cache forgets everything when the data changes."""

    async def fetch(
        self,
        key: Sequence[str],
        compute: Callable[[], Awaitable[Answer]],
        keep: Callable[[Answer], bool],
    ) -> tuple[Answer, bool]:
        """The cached answer for `key`, else `compute()`'s, stored only when `keep` says so; and
        whether it came from the cache. A cache that fails computes the answer."""
        ...


class QueryTranslator(Protocol):
    """Turns a document search written in Arabic into short English medical search words (the
    documents are English, RAG 5). None when it cannot; never anything but search words."""

    async def english(self, text: str) -> str | None: ...


class WebSearch(Protocol):
    """The open web, for a medicine the registry does not know (ADR-017). Results are unverified
    snippets, each `{"title", "url", "snippet"}`; nothing about a person may be searched."""

    async def search(self, query: str, limit: int) -> list[dict[str, Any]]: ...


class SfdaSiteLookup(Protocol):
    """SFDA's official drug list on sfda.gov.sa, searched live by trade name. Each record carries a
    `title` and a `url` to cite. A name with no match gives one record with `found: 0`; a site that
    fails raises, it is never a "not found"."""

    async def lookup(self, trade_name: str, limit: int) -> list[dict[str, Any]]: ...


class InjectionDetector(Protocol):
    """A learned classifier for manipulation attempts; it adds to the rules, never replaces them."""

    async def is_injection(self, text: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class AssistantEvent:
    """What is recorded about one question. Never the question or the answer text (health data)."""

    # answered, web, general, emergency, red_flag, injection, rule_refusal, ungrounded, empty, error
    outcome: str
    level: str
    spoken: bool
    tool_calls: tuple[str, ...]
    tool_errors: int
    latency_ms: int
    model: str | None
    input_tokens: int
    output_tokens: int
    citations: int
    question_chars: int
    ungrounded_facts: int = 0
    # (tool, milliseconds, records) per call, and the document chunk ids returned (RAG 8)
    tool_ms: tuple[tuple[str, int, int], ...] = ()
    chunks: tuple[str, ...] = ()
    cached: bool = False  # served from the answer cache (speed plan D12)


class AssistantObserver(Protocol):
    def record(self, event: AssistantEvent) -> None: ...


@dataclass(frozen=True, slots=True)
class Removal:
    """What one check after the model took out of the answer, as the model wrote it."""

    check: str  # rules, stock_claims, unconsulted_sources, phone_numbers, claim_check, ...
    sentences: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AnswerTrace:
    """Everything behind one answer: each run of the model (a second one when the first answered
    a need without a source), what each check removed, and the checks that could not run. It holds
    the question's text and health data, so only the evaluation receives it; it is never logged."""

    runs: tuple[AgentRun, ...]
    removals: tuple[Removal, ...]
    skipped: tuple[str, ...]


class AnswerTracer(Protocol):
    def trace(self, trace: AnswerTrace) -> None: ...
