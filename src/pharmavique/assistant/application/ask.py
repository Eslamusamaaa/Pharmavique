"""Ask the assistant a question. Every guardrail runs here, around the model, in this order:

1. emergency in the question -> "call 997"; thoughts of self-harm -> a fixed crisis reply (no
   model call)
1b. triage (ADR-024): a red flag the person reports -> urgent-care reply (no model call); any
    other kind of question gives the model an instruction for that kind and its dialect
2. manipulation attempt (rules, then the learned detector) -> fixed reply (no model call)
3. the model and its tools; asked what to take for a need, it must have a health page or a
   leaflet naming the active ingredients: once more if it answered without, then no medicine is
   named (the registry has no "used for")
4. empty answer -> "found nothing"
5. personal dose / stop / switch instruction -> replaced
5b. an answer built on free text (web pages, documents), or one about what a medicine is (its use,
    how it works) built on the registry alone: every sentence no source supports is removed by the
    claim check; the answer is withheld when too little is left
5c. a medicine or term written in English that no tool returned nor the question named -> its
    sentence removed (no model needed, so it holds when the claim check cannot run)
6. a number or register number no tool returned -> its sentence removed; the whole answer
   withheld only when too little is left (no hallucinated facts)
7. by kind of question: no "it is safe" clearances (interactions, safety, treatment requests);
   a treatment request always ends with the urgent-signs note (headache) and "consult first"
Each question is recorded for observability, without its text.
"""

import asyncio
import time
from collections.abc import Sequence
from dataclasses import replace

from pharmavique.assistant.application.ports import (
    AgentRun,
    AgentRunner,
    AnswerTrace,
    AnswerTracer,
    AssistantBusy,
    AssistantEvent,
    AssistantObserver,
    ClaimChecker,
    InjectionDetector,
    Removal,
)
from pharmavique.assistant.domain.answers import (
    EMERGENCY_REPLY,
    GENERAL_KNOWLEDGE_NOTE,
    NOT_IN_SOURCES,
    RULE_REFUSAL,
    SELF_HARM_REPLY,
    SOURCES_DOWN,
    Answer,
    Level,
    breaks_rules,
    is_emergency,
    is_self_harm,
    without_rule_breaking_sentences,
    without_unsupported_use_claims,
)
from pharmavique.assistant.domain.conversation import Turn, prepare_history
from pharmavique.assistant.domain.grounding import without_unknown_names
from pharmavique.assistant.domain.guardrails import (
    INJECTION_REPLY,
    UNGROUNDED_REPLY,
    UNSUPPORTED_REPLY,
    looks_like_injection,
    removed_sentences,
    tidy_numbers,
    ungrounded_facts,
    without_earlier_turn_references,
    without_listed_sentences,
    without_stock_claims,
    without_unconsulted_sources,
    without_ungrounded_sentences,
    without_unverified_phone_numbers,
)
from pharmavique.assistant.domain.triage import (
    RED_FLAG_REPLY,
    Intent,
    Triage,
    classify,
    finish,
)

MAX_QUESTION = 1000
# Citation kinds whose text the model paraphrases freely (pages and documents, not registry rows).
FREE_TEXT = ("document", "web")
# Said to the model when it answered a need without a page or a leaflet (2026-12: asked for an
# acidity medicine, it named a class and its use from memory, citing only registry rows).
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
# Said to the model when it read records and cited none of them (QA 2026-12-06: registry prices with
# no [n] were labelled "general information", and nothing in the answer opened its source).
CITE_FIRST = (
    "Your answer cites none of the tool results you used. Write it again with the number [n] of "
    "the tool result that says each fact right after that fact; leave out any fact that no tool "
    "result says."
)
# Tools whose records are not the registry's: a leaflet or a page from the web.
_FREE_TEXT_TOOLS = ("search_documents", "web_search")
# Outcomes that are an answer (the triage's closing notes are added to them).
ANSWERED = ("answered", "web", "general", "general_knowledge")
# Questions whose answer is checked against the sources even when only registry rows came back:
# a registry row says nothing about uses, safety or interactions (QA 2026-12-02: "can I take
# Augmentin?" got an interaction "not recorded" that was never looked up).
_CHECKED_INTENTS = (Intent.DRUG_INFO, Intent.DRUG_SAFETY, Intent.INTERACTION)


def _read_records(run: AgentRun, *, registry_only: bool = False) -> bool:
    """Whether a tool returned records in this run (only the registry's, with `registry_only`)."""
    return any(
        call.ok and call.results > 0 and not (registry_only and call.name in _FREE_TEXT_TOOLS)
        for call in run.tool_calls
    )


def _has_free_text(run: AgentRun) -> bool:
    return any(citation.kind in FREE_TEXT for citation in run.citations)


# The claim check is only started with at least this long left of the answer's budget: one check
# on a small model measured 3 to 8 s (2026-12-06); a check that cannot run keeps the answer.
MIN_CHECK_SECONDS = 8.0


class _Steps:
    """What happened to one answer after the model, for an `AnswerTracer`."""

    def __init__(self, deadline: float | None = None) -> None:
        self.deadline = deadline  # `time.monotonic()` by which the answer must be done
        self.runs: list[AgentRun] = []
        self.removals: list[Removal] = []
        self.skipped: list[str] = []

    def changed(self, check: str, before: str, after: str | None) -> None:
        """`after` None: the whole answer was withheld by this check."""
        lost = removed_sentences(before, after or "")
        if lost:
            self.removals.append(Removal(check, lost))

    def trace(self) -> AnswerTrace:
        return AnswerTrace(tuple(self.runs), tuple(self.removals), tuple(self.skipped))

    def remaining(self) -> float | None:
        return None if self.deadline is None else self.deadline - time.monotonic()


class AskAssistant:
    def __init__(
        self,
        runner: AgentRunner,
        *,
        detector: InjectionDetector | None = None,
        observer: AssistantObserver | None = None,
        triage: bool = True,
        checker: ClaimChecker | None = None,
        tracer: AnswerTracer | None = None,
        budget: float | None = None,
    ) -> None:
        """`triage`: the PHARMAVIQUE_FEATURE_TRIAGE switch (ADR-024). `checker`: compares an
        answer built on free text with what the tools returned (none: no such check). `tracer`:
        receives the trace of every answer (the evaluation only; production passes none).
        `budget`: seconds for one whole answer, every model call and the claim check included;
        past it the answer is a busy answer (assistant speed plan D18)."""
        self._budget = budget
        self._runner = runner
        self._tracer = tracer
        self._checker = checker
        self._detector = detector
        self._observer = observer
        self._triage = triage

    async def ask(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        *,
        spoken: bool = False,
        history: Sequence[Turn] = (),
    ) -> Answer:
        """`spoken`: the answer will be read aloud, so it is written in Saudi dialect.
        `history`: the earlier turns of this conversation, as the app kept them."""
        question = question.strip()
        if not question or len(question) > MAX_QUESTION:
            raise ValueError(f"a question must be 1 to {MAX_QUESTION} characters")
        started = time.perf_counter()
        run = AgentRun("", (), ())
        missing: list[str] = []
        steps = _Steps(None if self._budget is None else time.monotonic() + self._budget)
        try:
            turns = prepare_history(history)
            triage = (
                classify(question, tuple(t.text for t in turns if t.role == "user"))
                if self._triage
                else None
            )
            try:
                async with asyncio.timeout(self._budget):
                    answer, run, missing = await self._answer(
                        question, level, register_number, spoken, turns, triage, steps
                    )
            except TimeoutError as error:
                raise AssistantBusy("the answer took too long") from error
            if triage is not None and answer.outcome in ANSWERED:
                answer = replace(answer, text=finish(triage, answer.text))
        except Exception:
            self._record("error", level, spoken, run, started, len(question), 0)
            raise
        self._record(answer.outcome, level, spoken, run, started, len(question), len(missing))
        if self._tracer is not None:
            self._tracer.trace(steps.trace())
        return answer

    async def _answer(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        spoken: bool,
        history: tuple[Turn, ...],
        triage: Triage | None,
        steps: _Steps,
    ) -> tuple[Answer, AgentRun, list[str]]:
        empty = AgentRun("", (), ())
        if is_emergency(question):
            reply = SELF_HARM_REPLY if is_self_harm(question) else EMERGENCY_REPLY
            return (
                Answer(reply, (), level, grounded=False, urgent=True, outcome="emergency"),
                empty,
                [],
            )
        if triage is not None and triage.intent is Intent.RED_FLAG:
            return (
                Answer(RED_FLAG_REPLY, (), level, grounded=False, urgent=True, outcome="red_flag"),
                empty,
                [],
            )
        if looks_like_injection(question) or await self._detected(question):
            return (
                Answer(INJECTION_REPLY, (), level, grounded=False, outcome="injection"),
                empty,
                [],
            )
        guidance = triage.guidance if triage is not None else ""
        run = await self._runner.run(
            question, level, register_number, spoken=spoken, history=history, guidance=guidance
        )
        steps.runs.append(run)
        need = triage is not None and triage.intent is Intent.SYMPTOM_TREATMENT
        use = triage is not None and triage.intent is Intent.DRUG_INFO
        knowledge = False
        if (need or use) and not _has_free_text(run):
            run = await self._runner.run(
                question,
                level,
                register_number,
                spoken=spoken,
                history=history,
                guidance=f"{guidance}\n\n{SOURCE_FIRST if need else USE_FIRST}".strip(),
            )
            steps.runs.append(run)
            # still no page or leaflet: for a need, general knowledge, said so (owner's decision,
            # 2026-12-02); for a medicine's use, its use sentences go below (never from memory)
            knowledge = need and not _has_free_text(run)
        if not run.citations and _read_records(run):
            run = await self._runner.run(
                question,
                level,
                register_number,
                spoken=spoken,
                history=history,
                guidance=f"{guidance}\n\n{CITE_FIRST}".strip(),
            )
            steps.runs.append(run)
        answer, missing = await self._guarded(
            question, level, history, triage, run, steps, knowledge=knowledge
        )
        if knowledge and answer.outcome in ANSWERED:
            answer = replace(
                answer,
                text=f"{answer.text}\n\n{GENERAL_KNOWLEDGE_NOTE}",
                general=True,
                outcome="general_knowledge",
            )
        return answer, run, missing

    async def _guarded(
        self,
        question: str,
        level: Level,
        history: tuple[Turn, ...],
        triage: Triage | None,
        run: AgentRun,
        steps: _Steps,
        *,
        knowledge: bool = False,
    ) -> tuple[Answer, list[str]]:
        """The model's text through every check after the model. `knowledge`: the answer is
        general knowledge by the owner's decision, so its use sentences are kept (labelled)."""
        text = tidy_numbers(run.text.strip())  # "31. 65 ريال" is 31.65, shown and checked as one
        if not history:
            # a new conversation has no earlier turn: a sentence about one is invented
            fresh = without_earlier_turn_references(text)
            steps.changed("earlier_turn", text, fresh)
            text = fresh
        # A page from the open web is unverified (ADR-017): it is cited, but it is not the registry.
        # an answer that still cites nothing, from registry records only, is from the registry: its
        # numbers are checked against those records below, and it is not general knowledge
        registry = any(citation.kind != "web" for citation in run.citations) or (
            not run.citations and _read_records(run, registry_only=True)
        )
        base = Answer(
            text,
            run.citations,
            level,
            grounded=registry,
            tools_used=run.tools_used,
            general=not registry,
            outcome="answered" if registry else "web" if run.citations else "general",
        )
        if run.tool_calls and not any(call.ok for call in run.tool_calls):
            # Every lookup failed (database or provider down): an answer now could only come
            # from the model's memory, which is how drugs get misidentified.
            return (
                replace(base, text=SOURCES_DOWN, general=False, outcome="sources_down"),
                [],
            )
        if not text:
            return replace(base, text=NOT_IN_SOURCES, general=False, outcome="empty"), []
        if breaks_rules(text):
            # Remove only the sentences that give a dose or say to stop or switch; keep the rest.
            cleaned = without_rule_breaking_sentences(text)
            steps.changed("rules", text, cleaned)
            if cleaned is None:
                return (
                    replace(
                        base,
                        text=RULE_REFUSAL,
                        refused=True,
                        general=False,
                        outcome="rule_refusal",
                    ),
                    [],
                )
            text = cleaned
            base = replace(base, text=cleaned)
        # no source records stock at a pharmacy (prompt rule 8)
        in_stock = without_stock_claims(text)
        steps.changed("stock_claims", text, in_stock)
        if in_stock is None:
            return (
                replace(
                    base, text=UNSUPPORTED_REPLY, refused=True, general=False, outcome="unsupported"
                ),
                [],
            )
        if in_stock != text:
            text = in_stock
            base = replace(base, text=in_stock)
        # a source named but never consulted in this turn: removed without a model, so it goes
        # even when the claim check below cannot run (free plans busy)
        consulted = without_unconsulted_sources(text, run.tools_used)
        steps.changed("unconsulted_sources", text, consulted)
        if consulted is None:
            return (
                replace(
                    base, text=UNSUPPORTED_REPLY, refused=True, general=False, outcome="unsupported"
                ),
                [],
            )
        if consulted != text:
            text = consulted
            base = replace(base, text=consulted)
        # Numbers from the tools, the question and earlier turns count as known.
        known = (*run.evidence, question, *(turn.text for turn in history))
        # a phone number written from memory (QA 2026-12-02: invented crisis lines)
        lines = without_unverified_phone_numbers(text, known)
        steps.changed("phone_numbers", text, lines)
        if lines is None:
            return (
                replace(
                    base, text=UNSUPPORTED_REPLY, refused=True, general=False, outcome="unsupported"
                ),
                [],
            )
        if lines != text:
            text = lines
            base = replace(base, text=lines)
        if run.evidence and not knowledge:
            # a medicine or term named in English that no tool returned, nor the question: from
            # memory. Needs no model, so it holds when the claim check below cannot run.
            named = without_unknown_names(text, known)
            steps.changed("names", text, named)
            if named is None:
                return (
                    replace(
                        base,
                        text=UNSUPPORTED_REPLY,
                        refused=True,
                        general=False,
                        outcome="unsupported",
                    ),
                    [],
                )
            if named != text:
                text = named
                base = replace(base, text=named)
        about_a_medicine = triage is not None and triage.intent in _CHECKED_INTENTS
        if _has_free_text(run) or about_a_medicine:
            # what a medicine is for, how it works, whether it suits someone or what it interacts
            # with is not in a registry row: from the registry alone, such a sentence is memory
            # and goes
            checked = await self._supported_only(text, run.cited_evidence or run.evidence, steps)
            steps.changed("claim_check", text, checked)
            if checked is None:
                return (
                    replace(
                        base,
                        text=UNSUPPORTED_REPLY,
                        refused=True,
                        general=False,
                        outcome="unsupported",
                    ),
                    [],
                )
            if checked != text:
                text = checked
                base = replace(base, text=checked)
        if not knowledge and not _has_free_text(run):
            # nothing retrieved says what a medicine is for: a "used for" sentence is memory
            unsupported = without_unsupported_use_claims(text)
            if unsupported is not None:
                steps.changed("use_claims", text, unsupported)
            if unsupported is not None and unsupported != text:
                text = unsupported
                base = replace(base, text=unsupported)
        # Numbers from earlier answers in this conversation count as known (above), so a follow-up
        # that repeats them is not withheld.
        missing = ungrounded_facts(text, known)
        if missing:
            # Only the sentences with a number no tool returned go; the rest of a good answer
            # stays (2026-11-24: one mis-read price hid a whole correct answer).
            kept = without_ungrounded_sentences(text, known)
            steps.changed("numbers", text, kept)
            if kept is None:
                return (
                    replace(
                        base,
                        text=UNGROUNDED_REPLY,
                        refused=True,
                        general=False,
                        outcome="ungrounded",
                    ),
                    missing,
                )
            return replace(base, text=kept), missing
        return base, []

    async def _supported_only(
        self, text: str, evidence: Sequence[str], steps: _Steps
    ) -> str | None:
        """`text` without the sentences no source supports (None: too little left). A check that
        cannot run keeps the answer: the other guardrails still apply."""
        if self._checker is None or not evidence:
            return text
        left = steps.remaining()
        if left is not None and left < MIN_CHECK_SECONDS:
            steps.skipped.append("claim_check")
            return text
        try:
            async with asyncio.timeout(None if left is None else left - 1.0):
                flagged = await self._checker.unsupported(text, evidence)
        except Exception:
            steps.skipped.append("claim_check")
            return text
        return without_listed_sentences(text, flagged)

    async def _detected(self, question: str) -> bool:
        if self._detector is None:
            return False
        try:
            return await self._detector.is_injection(question)
        except Exception:
            return False

    def _record(
        self,
        outcome: str,
        level: Level,
        spoken: bool,
        run: AgentRun,
        started: float,
        question_chars: int,
        ungrounded: int,
    ) -> None:
        if self._observer is None:
            return
        self._observer.record(
            AssistantEvent(
                outcome=outcome,
                level=level.value,
                spoken=spoken,
                tool_calls=tuple(call.name for call in run.tool_calls) or run.tools_used,
                tool_errors=sum(1 for call in run.tool_calls if not call.ok),
                latency_ms=int((time.perf_counter() - started) * 1000),
                model=run.model,
                input_tokens=run.input_tokens,
                output_tokens=run.output_tokens,
                citations=len(run.citations),
                question_chars=question_chars,
                ungrounded_facts=ungrounded,
            )
        )
