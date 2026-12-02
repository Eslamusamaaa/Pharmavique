"""What a medicine is for is not in the registry. When someone asks what to take for a need, the
active ingredients must come from a health page or a leaflet, cited; then the registry products with
them. Without such a source the assistant names no medicine from memory. When someone asks what a
medicine is for and only the registry was read, every sentence the registry does not support goes.

Generic: the fakes use invented medicines, and nothing here knows a condition.
"""

from collections.abc import Sequence

from pharmavique.assistant.application.ask import SOURCE_FIRST, AskAssistant
from pharmavique.assistant.application.ports import AgentRun
from pharmavique.assistant.domain.answers import NO_NEED_SOURCE_REPLY, Citation, Level
from pharmavique.assistant.domain.conversation import Turn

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
    """Answers with the given runs in order and records the guidance of each call."""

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
    ) -> AgentRun:
        self.guidance.append(guidance)
        return self.runs[min(len(self.guidance), len(self.runs)) - 1]


class Checker:
    def __init__(self, flagged: list[str]) -> None:
        self.flagged = flagged
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        self.calls.append((answer, tuple(sources)))
        return self.flagged


def run(text: str, *citations: Citation) -> AgentRun:
    return AgentRun(text, citations, ("search_drugs",), evidence=("ZORVEX: ZORVASTATIN",))


async def test_a_need_answered_from_memory_is_asked_again_for_a_source() -> None:
    runner = Runner(run(FROM_MEMORY, REG), run(FROM_PAGE, WEB, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(NEED, Level.PATIENT, None)

    assert len(runner.guidance) == 2
    assert SOURCE_FIRST in runner.guidance[1]
    assert FROM_PAGE in answer.text
    assert "reduces stomach acid" not in answer.text


async def test_a_need_with_no_source_after_the_second_try_names_no_medicine() -> None:
    runner = Runner(run(FROM_MEMORY, REG), run(FROM_MEMORY, REG))

    answer = await AskAssistant(runner, checker=Checker([])).ask(NEED, Level.PATIENT, None)

    assert answer.text == NO_NEED_SOURCE_REPLY
    assert answer.outcome == "no_source"
    assert answer.citations == ()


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
