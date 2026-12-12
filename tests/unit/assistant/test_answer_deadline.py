"""One deadline for a whole answer (assistant speed plan D18).

A background job is stopped after `job_timeout_seconds` (90 s), while one agent run alone may take
150 s and the claim check 60 s more: the job died with the money spent and no answer. Now the
answer has one budget, below the job's limit, and the claim check only starts when there is time
left for it.
"""

import asyncio
from collections.abc import Sequence

import pytest

from pharmavique.assistant.application.ask import MIN_CHECK_SECONDS, AskAssistant
from pharmavique.assistant.application.ports import AgentRun, AssistantBusy
from pharmavique.assistant.domain.answers import Citation, Level
from pharmavique.assistant.domain.conversation import Turn

DOC = Citation("doc:1", "label", "https://example.org/b", "document", None)
TEXT = "Eye drops lower pressure [1]."


class Runner:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds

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
        await asyncio.sleep(self.seconds)
        return AgentRun(TEXT, (DOC,), ("search_documents",), evidence=("eye drops lower pressure",))


class Checker:
    def __init__(self) -> None:
        self.calls = 0

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        self.calls += 1
        return []


async def test_an_answer_past_its_budget_is_a_busy_answer_not_a_killed_job() -> None:
    assistant = AskAssistant(Runner(5), triage=False, budget=0.05)

    with pytest.raises(AssistantBusy):
        await assistant.ask("q", Level.PATIENT, None)


async def test_the_claim_check_is_not_started_without_time_left_for_it() -> None:
    checker = Checker()
    assistant = AskAssistant(Runner(0), triage=False, checker=checker, budget=MIN_CHECK_SECONDS / 2)

    answer = await assistant.ask("q", Level.PATIENT, None)

    assert checker.calls == 0
    assert answer.text.startswith("Eye drops lower pressure")


async def test_with_time_left_the_claim_check_runs() -> None:
    checker = Checker()
    assistant = AskAssistant(Runner(0), triage=False, checker=checker, budget=60)

    await assistant.ask("q", Level.PATIENT, None)

    assert checker.calls == 1


def test_the_answer_budget_stays_below_the_job_limit() -> None:
    from pharmavique.bootstrap.ai import answer_budget
    from pharmavique.bootstrap.settings import Settings

    settings = Settings(_env_file=None)

    assert answer_budget(settings) < settings.job_timeout_seconds
    assert answer_budget(settings.model_copy(update={"job_timeout_seconds": 40})) == 30
