"""What a medicine is for is not in the registry. When someone asks what to take for a need, the
active ingredients must come from a health page or a leaflet, cited; then the registry products with
them. Only when the review step's instruction still finds no such source does the assistant answer
from general knowledge, saying so (owner's decision, 2026-12-02). When someone asks what a
medicine is for and only the registry was read, every sentence the registry does not support goes.

Generic: the fakes use invented medicines, and nothing here knows a condition.
"""

from collections.abc import Sequence

from pharmavique.assistant.application.ask import AskAssistant
from pharmavique.assistant.application.ports import AgentRun, Draft, Review, ToolCall
from pharmavique.assistant.application.review import CITE_FIRST, SOURCE_FIRST, USE_FIRST
from pharmavique.assistant.domain.answers import GENERAL_KNOWLEDGE_NOTE, Citation, Level
from pharmavique.assistant.domain.conversation import Turn
from pharmavique.assistant.domain.triage import classify

WEB = Citation("web:1", "page", "https://health.example.gov/a", "web", None)
DOC = Citation("doc:1", "label", "https://example.org/b", "document", None)
REG = Citation("catalog:1", "ZORVEX", "https://example.org/c", "catalog", None)

NEED = "انا عايز دواء الحموضة"  # a person asks what to take (Egyptian wording)
DRUG_USE = "zorvex بيعالج ايه"  # a person asks what a medicine is for

FROM_MEMORY = (
    "Zorvastatin reduces stomach acid. ZORVEX is a registered tablet that contains zorvastatin [1]."
)
FROM_PAGE = "Pages name zorvastatin for this [1]. ZORVEX contains it [2]."


class Runner:
    """Plays the review step inside one run: each scripted answer is a draft the review reads;
    an instruction moves on to the next answer. `guidance` holds the triage guidance, then every
    instruction the review gave, in order."""

    def __init__(self, *runs: AgentRun) -> None:
        self.runs = list(runs)
        self.guidance: list[str] = []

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
        progress: object = None,
    ) -> AgentRun:
        self.guidance.append(guidance)
        for index, scripted in enumerate(self.runs):
            kinds = frozenset(c.kind for c in scripted.citations)
            said = review(Draft(scripted.text, kinds, scripted.tool_calls)) if review else None
            if said is None or index == len(self.runs) - 1:
                return scripted
            self.guidance.append(said)
        return self.runs[-1]


class Checker:
    def __init__(self, flagged: list[str]) -> None:
        self.flagged = flagged
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        self.calls.append((answer, tuple(sources)))
        return self.flagged


LOOKUP = (ToolCall("search_drugs", True, 5, 1),)


def run(text: str, *citations: Citation) -> AgentRun:
    return AgentRun(
        text, citations, ("search_drugs",), evidence=("ZORVEX: ZORVASTATIN",), tool_calls=LOOKUP
    )


async def test_a_need_answered_from_memory_is_asked_again_for_a_source() -> None:
    runner = Runner(run(FROM_MEMORY, REG), run(FROM_PAGE, WEB, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(NEED, Level.PATIENT, None)

    assert len(runner.guidance) == 2
    assert SOURCE_FIRST in runner.guidance[1]
    assert FROM_PAGE in answer.text
    assert "reduces stomach acid" not in answer.text


async def test_with_no_source_after_the_second_try_it_answers_from_general_knowledge() -> None:
    runner = Runner(run(FROM_MEMORY, REG), run(FROM_MEMORY, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(NEED, Level.PATIENT, None)

    # the use sentence stays, labelled as general knowledge without a source
    assert "Zorvastatin reduces stomach acid." in answer.text
    assert GENERAL_KNOWLEDGE_NOTE in answer.text
    assert answer.outcome == "general_knowledge"
    assert answer.general


async def test_general_knowledge_still_never_gives_a_dose() -> None:
    dose = f"{FROM_MEMORY} خذ حبتين كل ٨ ساعات."
    runner = Runner(run(dose, REG), run(dose, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(NEED, Level.PATIENT, None)

    assert "حبتين" not in answer.text


async def test_a_need_answered_from_a_page_or_a_leaflet_runs_once() -> None:
    for source in (WEB, DOC):
        runner = Runner(run(FROM_PAGE, source, REG))

        answer = await AskAssistant(runner, checker=Checker([])).ask(NEED, Level.PATIENT, None)

        assert len(runner.guidance) == 1
        assert FROM_PAGE in answer.text


async def test_what_a_medicine_is_for_from_the_registry_alone_is_checked() -> None:
    checker = Checker(["Zorvastatin reduces stomach acid."])
    runner = Runner(run(FROM_MEMORY, REG))

    answer = await AskAssistant(runner, checker=checker).ask(DRUG_USE, Level.PATIENT, None)

    assert checker.calls
    assert checker.calls[0][1] == ("ZORVEX: ZORVASTATIN",)
    assert "reduces stomach acid" not in answer.text
    assert "ZORVEX is a registered tablet that contains zorvastatin [1]." in answer.text


async def test_what_a_medicine_is_for_without_a_leaflet_or_page_is_asked_again() -> None:
    # QA 2026-12-06: the owner wants every medicine's use, from a leaflet or a trusted health page
    runner = Runner(run(FROM_MEMORY, REG), run(FROM_PAGE, DOC, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(DRUG_USE, Level.PATIENT, None)

    assert len(runner.guidance) == 2
    assert USE_FIRST in runner.guidance[1]
    assert FROM_PAGE in answer.text


async def test_what_a_medicine_is_for_is_never_answered_from_memory() -> None:
    checker = Checker(["Zorvastatin reduces stomach acid."])
    runner = Runner(run(FROM_MEMORY, REG), run(FROM_MEMORY, REG))

    answer = await AskAssistant(runner, checker=checker).ask(DRUG_USE, Level.PATIENT, None)

    assert len(runner.guidance) == 2
    assert "reduces stomach acid" not in answer.text
    assert GENERAL_KNOWLEDGE_NOTE not in answer.text
    assert answer.outcome != "general_knowledge"


def test_the_drug_information_guidance_asks_for_the_use_from_a_leaflet_or_the_web() -> None:
    guidance = classify(DRUG_USE).guidance

    assert "search_documents" in guidance
    assert "web_search" in guidance


UNCITED = "ZORVEX is a registered tablet that contains zorvastatin."
CITED = "ZORVEX is a registered tablet that contains zorvastatin [1]."
PRICE = "كم سعر zorvex؟"  # a question with no use asked, so only the citation rule applies


def records(text: str, *citations: Citation) -> AgentRun:
    """A run whose registry lookup returned a record."""
    return AgentRun(
        text,
        citations,
        ("search_drugs",),
        evidence=("ZORVEX: ZORVASTATIN",),
        tool_calls=(ToolCall("search_drugs", True, 5, 1),),
    )


async def test_an_answer_that_cites_none_of_the_records_it_read_is_asked_again() -> None:
    # QA 2026-12-06: registry prices with no [n] were labelled "general information"
    runner = Runner(records(UNCITED), records(CITED, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(PRICE, Level.PATIENT, None)

    assert len(runner.guidance) == 2
    assert CITE_FIRST in runner.guidance[1]
    assert answer.text == CITED
    assert answer.citations == (REG,)


async def test_an_answer_still_uncited_from_registry_records_is_not_called_general() -> None:
    runner = Runner(records(UNCITED), records(UNCITED))

    answer = await AskAssistant(runner, checker=Checker([])).ask(PRICE, Level.PATIENT, None)

    assert answer.grounded
    assert not answer.general


async def test_an_answer_with_no_records_read_is_not_asked_for_citations() -> None:
    nothing = (ToolCall("search_drugs", True, 5, 0),)
    runner = Runner(AgentRun("general words", (), ("search_drugs",), tool_calls=nothing))

    await AskAssistant(runner, checker=Checker([])).ask(PRICE, Level.PATIENT, None)

    assert len(runner.guidance) == 1
