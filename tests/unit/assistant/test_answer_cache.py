"""Repeated questions are answered from the cache (assistant speed plan D12), under its conditions:
no earlier turns, nothing personal, a key without any user id, only answers whose every check ran,
and nothing left once the data changes."""

from collections.abc import Sequence

from pharmavique.assistant.application.ask import AskAssistant, answer_key
from pharmavique.assistant.application.ports import AgentRun, AssistantEvent, ToolCall
from pharmavique.assistant.domain.answers import Answer, Citation, Level
from pharmavique.assistant.domain.conversation import Turn
from pharmavique.assistant.infrastructure.answer_cache import ReadCacheAnswers, decode, encode
from pharmavique.foundation.kv import MemoryStore
from pharmavique.foundation.read_cache import ReadCache

CITE = Citation("catalog:1-1", "ZORVEX", "https://s/1", "catalog", None)
PRICE = "كم سعر زورفكس؟"


class Runner:
    def __init__(self, text: str = "ZORVEX costs 10 [1].") -> None:
        self.text = text
        self.calls = 0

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
        self.calls += 1
        return AgentRun(
            self.text,
            (CITE,),
            ("drug_details",),
            evidence=("ZORVEX price 10",),
            tool_calls=(ToolCall("drug_details", True, 5, 1),),
        )


class Events:
    def __init__(self) -> None:
        self.seen: list[AssistantEvent] = []

    def record(self, event: AssistantEvent) -> None:
        self.seen.append(event)


def assistant(runner: Runner, store: MemoryStore, **options: object) -> AskAssistant:
    return AskAssistant(
        runner,
        cache=ReadCacheAnswers(ReadCache(store)),
        **options,  # type: ignore[arg-type]
    )


async def test_a_repeated_question_is_answered_from_the_cache() -> None:
    runner, store, events = Runner(), MemoryStore(), Events()
    ask = assistant(runner, store, observer=events)

    first = await ask.ask(PRICE, Level.PATIENT, None)
    again = await ask.ask("  كم سعر   زورفكس؟ ", Level.PATIENT, None)

    assert runner.calls == 1
    assert again == first
    assert [e.cached for e in events.seen] == [False, True]


async def test_a_question_with_earlier_turns_or_my_medicines_is_never_cached() -> None:
    runner, store = Runner(), MemoryStore()
    ask = assistant(runner, store)
    earlier = [Turn("user", "ايه هو زورفكس؟"), Turn("assistant", "دواء.")]

    await ask.ask(PRICE, Level.PATIENT, None, history=earlier)
    await ask.ask(PRICE, Level.PATIENT, None, history=earlier)
    await ask.ask(PRICE, Level.PATIENT, None, personal=True)
    await ask.ask(PRICE, Level.PATIENT, None, personal=True)

    assert runner.calls == 4


async def test_level_product_and_voice_each_get_their_own_answer() -> None:
    runner, store = Runner(), MemoryStore()
    ask = assistant(runner, store)

    await ask.ask(PRICE, Level.PATIENT, None)
    await ask.ask(PRICE, Level.PHARMACIST, None)
    await ask.ask(PRICE, Level.PATIENT, "1-1")
    await ask.ask(PRICE, Level.PATIENT, None, spoken=True)

    assert runner.calls == 4


def test_the_key_holds_no_user_and_ignores_spacing_and_case() -> None:
    key = answer_key("What is  ZORVEX?", Level.PATIENT, None, False)

    assert key == answer_key("what is zorvex?", Level.PATIENT, None, False)
    assert all("user" not in part for part in key)


async def test_an_answer_whose_claim_check_could_not_run_is_not_kept() -> None:
    class Failing:
        async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
            raise TimeoutError("busy")

    runner, store = Runner(), MemoryStore()
    ask = assistant(runner, store, checker=Failing())
    question = "zorvex بيعالج ايه"  # a medicine's use: the claim check runs

    await ask.ask(question, Level.PATIENT, None)
    await ask.ask(question, Level.PATIENT, None)

    assert runner.calls == 2


async def test_an_emergency_reply_is_not_kept() -> None:
    runner, store = Runner(), MemoryStore()
    ask = assistant(runner, store)

    for _ in range(2):
        answer = await ask.ask("بلعت علبة زورفكس كاملة", Level.PATIENT, None)
        assert answer.urgent

    stored = store._values
    assert not any(key.startswith("pv:c:") for key in stored)


async def test_a_data_refresh_forgets_every_cached_answer() -> None:
    runner, store = Runner(), MemoryStore()
    ask = assistant(runner, store)

    await ask.ask(PRICE, Level.PATIENT, None)
    await ReadCache(store, version_cache_seconds=0).invalidate_all()
    fresh = AskAssistant(runner, cache=ReadCacheAnswers(ReadCache(store, version_cache_seconds=0)))
    await fresh.ask(PRICE, Level.PATIENT, None)

    assert runner.calls == 2


def test_an_answer_survives_the_round_trip_through_the_store() -> None:
    original = Answer(
        "ZORVEX [1].",
        (Citation("document:c1", "label", "https://x", "document", None, "official", "2026"),),
        Level.PHARMACIST,
        grounded=True,
        tools_used=("search_documents",),
        outcome="answered",
    )

    assert decode(encode(original)) == original
