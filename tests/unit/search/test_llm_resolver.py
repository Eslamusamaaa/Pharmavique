"""The smart search's model: it calls the tools (web, then the registry by ingredient), and its
JSON answer is read strictly."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from pharmavique.search.domain.smart import Pick, ProductFacts, Resolution, WebSource
from pharmavique.search.infrastructure.llm_resolver import (
    LlmProductResolver,
    ResolveError,
    parse_resolution,
)


def test_the_answer_is_read_from_json_inside_prose() -> None:
    reply = (
        'Here: {"products": [{"register_number": "r1", "why": "web", "source": 2}, '
        '{"register_number": "r2", "why": "name", "source": null}, '
        '{"register_number": "r3", "why": "guess"}, {"why": "name"}, 5], '
        '"not_in_registry": ["Zorvex", 3]}'
    )

    assert parse_resolution(reply) == Resolution(
        (Pick("r1", "web", 2), Pick("r2", "name", None)), ("Zorvex",)
    )


def test_a_need_is_never_reported_as_a_name_missing_from_the_registry() -> None:
    reply = '{"kind": "need", "products": [], "not_in_registry": ["medicine for acidity"]}'

    assert parse_resolution(reply).not_in_registry == ()


@pytest.mark.parametrize("reply", ["", "nothing", "{broken", '{"products": "x"}'])
def test_anything_but_the_asked_json_is_a_failure(reply: str) -> None:
    with pytest.raises(ResolveError):
        parse_resolution(reply)


FACT = ProductFacts("r1", "ZORVA 10 MG", "زورفا", ("ZORVASTATIN CALCIUM",), "Tablet")


class Tools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def search_names(self, names: list[str]) -> dict[str, list[tuple[ProductFacts, float]]]:
        self.calls.append(("search_names", names))
        return {name: [] for name in names}

    async def products_with_ingredient(
        self, ingredients: list[str]
    ) -> dict[str, list[ProductFacts]]:
        self.calls.append(("products_with_ingredient", ingredients))
        return {ingredient: [FACT] for ingredient in ingredients}

    async def web_lookup(self, query: str) -> list[WebSource]:
        self.calls.append(("web_lookup", query))
        return [WebSource(1, "Cholesterol", "https://h.example.gov", "zorvastatin lowers it")]


class Model:
    """Looks the need up on the web, searches the registry by the ingredient, then answers."""

    def __init__(self) -> None:
        self.seen: list[Any] = []

    def bind_tools(self, tools: Any) -> "Model":
        self.tools = [t.name for t in tools]
        return self

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.seen.append(list(messages))
        turn = len(self.seen)
        if turn == 1:
            return AIMessage(
                "",
                tool_calls=[
                    {"name": "web_lookup", "args": {"query": "cholesterol medicines"}, "id": "a"}
                ],
            )
        if turn == 2:
            return AIMessage(
                "",
                tool_calls=[
                    {
                        "name": "products_with_ingredient",
                        "args": {"ingredients": ["zorvastatin"]},
                        "id": "b",
                    }
                ],
            )
        return AIMessage('{"products": [{"register_number": "r1", "why": "web", "source": 1}]}')


async def test_the_model_looks_up_the_web_then_the_registry_and_answers() -> None:
    model, tools = Model(), Tools()

    resolution = await LlmProductResolver(model).resolve("دواء الكوليسترول", tools)

    assert model.tools == ["search_names", "products_with_ingredient", "web_lookup"]
    assert tools.calls == [
        ("web_lookup", "cholesterol medicines"),
        ("products_with_ingredient", ["zorvastatin"]),
    ]
    assert resolution == Resolution((Pick("r1", "web", 1),), ())
    assert "دواء الكوليسترول" in model.seen[0][1].content
    web_reply = model.seen[1][-1].content
    assert "zorvastatin lowers it" in web_reply
    registry_reply = model.seen[2][-1].content
    assert "ZORVA 10 MG" in registry_reply


async def test_after_the_last_tool_round_the_answer_is_asked_without_tools() -> None:
    """A model that keeps calling tools gets its last question with no tools bound, so it can
    only answer."""

    class Searching:
        def __init__(self) -> None:
            self.unbound_calls = 0

        def bind_tools(self, tools: Any) -> "Bound":
            return Bound()

        async def ainvoke(self, messages: Any) -> AIMessage:
            self.unbound_calls += 1
            return AIMessage('{"products": [{"register_number": "r1", "why": "web", "source": 1}]}')

    class Bound:
        def __init__(self) -> None:
            self.turns = 0

        async def ainvoke(self, messages: Any) -> AIMessage:
            self.turns += 1
            call = {"name": "web_lookup", "args": {"query": "more"}, "id": f"c{self.turns}"}
            return AIMessage("", tool_calls=[call])

    model = Searching()

    resolution = await LlmProductResolver(model).resolve("q", Tools())

    assert resolution == Resolution((Pick("r1", "web", 1),), ())
    assert model.unbound_calls == 1
