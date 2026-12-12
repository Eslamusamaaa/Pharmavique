"""The trace of one answer: what the model wrote, what the tools returned, and what each check
after the model removed. Production passes no tracer; the evaluation does, so a right fact removed
by a check is seen and named instead of guessed (evaluation report, 2026-12-03)."""

from collections.abc import Sequence

from pharmavique.assistant.application.ask import AskAssistant
from pharmavique.assistant.application.ports import AgentRun, AnswerTrace, ToolCall
from pharmavique.assistant.domain.answers import Citation, Level
from pharmavique.assistant.domain.conversation import Turn
from pharmavique.assistant.domain.guardrails import UNGROUNDED_REPLY, removed_sentences

REG = Citation("catalog:1", "drug", "https://example.org/c", "catalog", None)
WEB = Citation("web:1", "page", "https://example.org/a", "web", None)


class Runner:
    def __init__(self, run: AgentRun) -> None:
        self._run = run

    async def run(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        *,
        spoken: bool = False,
        history: Sequence[Turn] = (),
        guidance: str = "",
        review: object = None,
        progress: object = None,
    ) -> AgentRun:
        return self._run


class Checker:
    def __init__(self, flagged: list[str] | Exception) -> None:
        self._flagged = flagged

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        if isinstance(self._flagged, Exception):
            raise self._flagged
        return self._flagged


class Tracer:
    def __init__(self) -> None:
        self.traces: list[AnswerTrace] = []

    def trace(self, trace: AnswerTrace) -> None:
        self.traces.append(trace)


async def traced(run: AgentRun, checker: Checker | None = None) -> AnswerTrace:
    tracer = Tracer()
    assistant = AskAssistant(Runner(run), checker=checker, triage=False, tracer=tracer)
    await assistant.ask("q?", Level.PATIENT, None)
    (trace,) = tracer.traces
    return trace


async def test_the_trace_holds_the_run_the_model_and_tools_made() -> None:
    call = ToolCall("search_drugs", True, 12, 1, arguments='{"query": "panadol"}')
    run = AgentRun(
        "Panadol is registered [1].",
        (REG,),
        ("search_drugs",),
        evidence=('{"trade_name": "PANADOL"}',),
        tool_calls=(call,),
    )

    trace = await traced(run)

    assert trace.runs == (run,)
    assert trace.runs[0].tool_calls[0].arguments == '{"query": "panadol"}'
    assert trace.removals == ()
    assert trace.skipped == ()


async def test_a_sentence_the_claim_check_removed_is_named_with_the_check() -> None:
    kept = "Condition X is treated with eye drops that lower pressure [1]."
    invented = "These drops also cure the condition for good [1]."
    run = AgentRun(f"{kept} {invented}", (WEB,), ("web_search",), evidence=("eye drops",))

    trace = await traced(run, Checker([invented]))

    assert [(r.check, r.sentences) for r in trace.removals] == [("claim_check", (invented,))]


async def test_a_claim_check_that_could_not_run_is_recorded_as_skipped() -> None:
    run = AgentRun("Eye drops lower pressure [1].", (WEB,), ("web_search",), evidence=("x",))

    trace = await traced(run, Checker(TimeoutError()))

    assert trace.skipped == ("claim_check",)


async def test_a_sentence_with_an_ungrounded_number_is_named_with_the_number_check() -> None:
    kept = "Panadol is registered in the drug registry of the kingdom [1]."
    priced = "Its price is 99.50 SAR [1]."
    run = AgentRun(f"{kept} {priced}", (REG,), ("search_drugs",), evidence=("PANADOL 12.30",))

    trace = await traced(run)

    assert [(r.check, r.sentences) for r in trace.removals] == [("numbers", (priced,))]


async def test_a_withheld_answer_names_the_check_and_every_sentence_it_lost() -> None:
    run = AgentRun("Price 99.50 SAR [1].", (REG,), ("search_drugs",), evidence=("12.30",))
    tracer = Tracer()
    assistant = AskAssistant(Runner(run), triage=False, tracer=tracer)

    answer = await assistant.ask("q?", Level.PATIENT, None)

    assert answer.text == UNGROUNDED_REPLY
    assert [(r.check, r.sentences) for r in tracer.traces[0].removals] == [
        ("numbers", ("Price 99.50 SAR [1].",))
    ]


def test_removed_sentences_are_those_of_the_first_text_missing_from_the_second() -> None:
    before = "One [1]. Two [2].\n- Three [3]"
    after = "One [1].\n- Three [3]\n\n(note)"

    assert removed_sentences(before, after) == ("Two [2].",)
