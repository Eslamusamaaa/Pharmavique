"""Ask the assistant a question. Every guardrail runs here, around the model, in this order:

1. emergency in the question -> "call 997"; thoughts of self-harm -> a fixed crisis reply (no
   model call)
1b. triage (ADR-024): a red flag the person reports -> urgent-care reply (no model call); any
    other kind of question gives the model an instruction for that kind and its dialect
2. manipulation attempt (rules, then the learned detector) -> fixed reply (no model call)
3. the model and its tools, with a review step inside the same conversation (`review.py`): an
   empty answer, one with no lookup, a need or a medicine's use answered without a health page or
   a leaflet, or an answer citing none of what it read gets one instruction and continues; a need
   still without a source is answered as general knowledge, said so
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
import contextlib
import time
from collections.abc import Sequence
from dataclasses import replace

from pharmavique.assistant.application.ports import (
    AgentRun,
    AgentRunner,
    AnswerCache,
    AnswerTrace,
    AnswerTracer,
    AssistantBusy,
    AssistantEvent,
    AssistantObserver,
    ClaimChecker,
    InjectionDetector,
    Progress,
    Removal,
    Step,
)
from pharmavique.assistant.application.review import answer_review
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
from pharmavique.shared_kernel.text import normalize_text

MAX_QUESTION = 1000
# Citation kinds whose text the model paraphrases freely (pages and documents, not registry rows).
FREE_TEXT = ("document", "web")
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


def _tell(progress: Progress | None, step: Step) -> None:
    """A step for the app; a listener that fails never stops the answer."""
    if progress is None:
        return
    with contextlib.suppress(Exception):  # showing progress is optional
        progress(step)


def answer_key(
    question: str, level: Level, register_number: str | None, spoken: bool
) -> tuple[str, ...]:
    """What a cached answer is found by (speed plan D12): the question as normalized for
    matching (case, Arabic letter forms, digits, spaces), the level, the product and whether it
    is read aloud. Never who asked."""
    return (
        "answer-v1",
        " ".join(normalize_text(question).split()),
        level.value,
        register_number or "",
        "spoken" if spoken else "written",
    )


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
        cache: AnswerCache | None = None,
    ) -> None:
        """`triage`: the PHARMAVIQUE_FEATURE_TRIAGE switch (ADR-024). `checker`: compares an
        answer built on free text with what the tools returned (none: no such check). `tracer`:
        receives the trace of every answer (the evaluation only; production passes none).
        `budget`: seconds for one whole answer, every model call and the claim check included;
        past it the answer is a busy answer (assistant speed plan D18). `cache`: finished answers
        to repeated questions (D12), only for a question with no earlier turns and nothing
        personal."""
        self._cache = cache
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
        progress: Progress | None = None,
        personal: bool = False,
    ) -> Answer:
        """`spoken`: the answer will be read aloud, so it is written in Saudi dialect.
        `history`: the earlier turns of this conversation, as the app kept them. `progress`: told
        each step while the answer is made (the app shows them, speed plan D9); the answer itself
        is only returned after every check. `personal`: the request carries something about the
        person (their saved medicines), so its answer is never cached."""
        question = question.strip()
        if not question or len(question) > MAX_QUESTION:
            raise ValueError(f"a question must be 1 to {MAX_QUESTION} characters")
        if self._cache is None or history or personal:
            return await self._ask(question, level, register_number, spoken, history, progress)
        started = time.perf_counter()
        complete: dict[str, bool] = {}

        async def compute() -> Answer:
            answer, every_check_ran = await self._ask_and_say(
                question, level, register_number, spoken, history, progress
            )
            complete["ok"] = every_check_ran
            return answer

        def keep(answer: Answer) -> bool:
            # only a whole answer: none that a check could not vet, no refusal, no urgent reply
            return (
                complete.get("ok", False)
                and answer.outcome in ANSWERED
                and not answer.refused
                and not answer.urgent
            )

        key = answer_key(question, level, register_number, spoken)
        answer, cached = await self._cache.fetch(key, compute, keep)
        if cached:
            self._record_cached(answer, level, spoken, started, len(question))
        return answer

    async def _ask(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        spoken: bool,
        history: Sequence[Turn],
        progress: Progress | None,
    ) -> Answer:
        answer, _ = await self._ask_and_say(
            question, level, register_number, spoken, history, progress
        )
        return answer

    async def _ask_and_say(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        spoken: bool,
        history: Sequence[Turn],
        progress: Progress | None,
    ) -> tuple[Answer, bool]:
        """The answer, and whether every check after the model could run."""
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
                        question, level, register_number, spoken, turns, triage, steps, progress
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
        return answer, not steps.skipped

    async def _answer(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        spoken: bool,
        history: tuple[Turn, ...],
        triage: Triage | None,
        steps: _Steps,
        progress: Progress | None = None,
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
            question,
            level,
            register_number,
            spoken=spoken,
            history=history,
            guidance=guidance,
            review=answer_review(triage),
            progress=progress,
        )
        steps.runs.append(run)
        need = triage is not None and triage.intent is Intent.SYMPTOM_TREATMENT
        # still no page or leaflet after the review asked for one: for a need, general knowledge,
        # said so (owner's decision, 2026-12-02); for a medicine's use, its use sentences go below
        knowledge = need and not _has_free_text(run)
        _tell(progress, Step("checking"))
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

    def _record_cached(
        self, answer: Answer, level: Level, spoken: bool, started: float, question_chars: int
    ) -> None:
        if self._observer is None:
            return
        self._observer.record(
            AssistantEvent(
                outcome=answer.outcome,
                level=level.value,
                spoken=spoken,
                tool_calls=(),
                tool_errors=0,
                latency_ms=int((time.perf_counter() - started) * 1000),
                model=None,
                input_tokens=0,
                output_tokens=0,
                citations=len(answer.citations),
                question_chars=question_chars,
                cached=True,
            )
        )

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
                tool_ms=tuple((c.name, c.duration_ms, c.results) for c in run.tool_calls),
                chunks=tuple(dict.fromkeys(i for c in run.tool_calls for i in c.chunk_ids)),
            )
        )
