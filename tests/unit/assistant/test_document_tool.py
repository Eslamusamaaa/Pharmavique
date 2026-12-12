"""The document tool: Arabic search words become English (RAG 5), a source filter (RAG 11), and
every passage tells the model whether it is an SFDA statement or a US label (RAG 10, 18)."""

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from pharmavique.assistant.domain.answers import Level
from pharmavique.assistant.infrastructure.langgraph_agent import LangGraphAgentRunner
from pharmavique.assistant.infrastructure.query_translator import ModelQueryTranslator

LABEL = {
    "chunk_id": "c1",
    "list": "us-labels",
    "title": "RASAGILINE: warnings",
    "text": "May cause sleepiness.",
    "source_ref": "https://dailymed.nlm.nih.gov/x",
    "trust": "unofficial_unverified",
    "fetched_at": "2026-12-01T00:00:00+00:00",
}


class ScriptedModel:
    def __init__(self, *replies: AIMessage) -> None:
        self.replies = list(replies)
        self.seen: list[list[BaseMessage]] = []

    def bind_tools(self, tools: Sequence[Any]) -> "ScriptedModel":
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> AIMessage:
        self.seen.append(list(messages))
        return self.replies.pop(0)


def call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": call_id}])


class Facts:
    """Only the document search is used here."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def __getattr__(self, name: str) -> Any:
        async def unused(*args: object, **kwargs: object) -> list[dict[str, Any]]:
            return []

        return unused

    async def documents(
        self,
        query: str,
        register_numbers: Sequence[str],
        limit: int,
        question: str = "",
        source: str = "",
    ) -> list[dict[str, Any]]:
        self.asked.append((query, source))
        return [dict(LABEL)]


class Translator:
    def __init__(self, answer: str | Exception | None) -> None:
        self.answer = answer
        self.calls = 0

    async def english(self, text: str) -> str | None:
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def searching(args: dict[str, Any]) -> ScriptedModel:
    return ScriptedModel(call("search_documents", args, "a"), AIMessage("x [1]"))


async def test_an_arabic_search_is_turned_into_english_words_first() -> None:
    facts, translator = Facts(), Translator("rasagiline somnolence")

    await LangGraphAgentRunner(
        searching({"query": "هل الرازاجيلين يسبب النعاس"}), facts, translator=translator
    ).run("سؤال", Level.PATIENT, None)

    assert facts.asked == [("rasagiline somnolence", "")]


async def test_an_english_search_is_not_sent_to_the_translator() -> None:
    facts, translator = Facts(), Translator("never used")

    await LangGraphAgentRunner(
        searching({"query": "rasagiline somnolence"}), facts, translator=translator
    ).run("سؤال", Level.PATIENT, None)

    assert facts.asked == [("rasagiline somnolence", "")]
    assert translator.calls == 0


async def test_a_failing_translator_keeps_the_words_as_written() -> None:
    facts = Facts()

    await LangGraphAgentRunner(
        searching({"query": "النعاس"}), facts, translator=Translator(TimeoutError())
    ).run("سؤال", Level.PATIENT, None)

    assert facts.asked == [("النعاس", "")]


async def test_the_source_filter_is_passed_and_an_unknown_one_is_a_tool_error() -> None:
    facts = Facts()
    model = ScriptedModel(
        call("search_documents", {"query": "liver", "source": "sfda"}, "a"),
        call("search_documents", {"query": "liver", "source": "blogs"}, "b"),
        AIMessage("x [1]"),
    )

    await LangGraphAgentRunner(model, facts).run("سؤال", Level.PATIENT, None)

    assert facts.asked == [("liver", "sfda")]
    tool_results = [m for m in model.seen[-1] if type(m).__name__ == "ToolMessage"]
    assert "source must be" in tool_results[1].content


async def test_a_us_label_is_marked_for_the_model_and_in_its_citation() -> None:
    model = searching({"query": "rasagiline"})

    run = await LangGraphAgentRunner(model, Facts()).run("سؤال", Level.PATIENT, None)

    shown = next(m for m in model.seen[-1] if type(m).__name__ == "ToolMessage").content
    assert '"trust":"unofficial_unverified"' in shown
    assert "not an SFDA statement" in shown
    assert run.citations[0].trust == "unofficial_unverified"
    assert run.citations[0].fetched_at == "2026-12-01T00:00:00+00:00"
    assert run.tool_calls[0].chunk_ids == ("c1",)


class Replying:
    def __init__(self, content: str) -> None:
        self.content = content

    async def ainvoke(self, prompt: str) -> AIMessage:
        return AIMessage(self.content)


async def test_the_translator_returns_search_words_only() -> None:
    assert await ModelQueryTranslator(Replying("rasagiline somnolence\n")).english("x") == (
        "rasagiline somnolence"
    )
    assert await ModelQueryTranslator(Replying("الرازاجيلين")).english("x") is None
    assert await ModelQueryTranslator(Replying("")).english("x") is None
