"""The identifying model: it searches with the registry tool, then answers JSON that is read
strictly."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from pharmavique.recognition.domain.scans import IdentifiedMedicine, MatchCandidate, ScanKind
from pharmavique.recognition.infrastructure.llm_identifier import (
    IdentifyError,
    LlmMedicineIdentifier,
    parse_medicines,
)


def test_the_medicines_are_read_from_json_inside_prose() -> None:
    reply = (
        'Sure: {"medicines": [{"source_text": "Augmentn 1 g", "name": "AUGMENTIN", '
        '"strength": "1 g", "form": null}, {"source_text": "", "name": "x"}, 5]}'
    )

    assert parse_medicines(reply) == [IdentifiedMedicine("Augmentn 1 g", "AUGMENTIN", "1 g", None)]


@pytest.mark.parametrize("reply", ["", "no json", "{broken", '{"medicines": "x"}'])
def test_anything_but_the_asked_json_is_a_failure(reply: str) -> None:
    with pytest.raises(IdentifyError):
        parse_medicines(reply)


class Finder:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def find(self, query: str, limit: int) -> list[MatchCandidate]:
        self.queries.append(query)
        return [MatchCandidate("r1", "أوجمنتين", "AUGMENTIN 1 G TAB", 0.95)]


class Model:
    """Asks for one search, then answers with what it found."""

    def __init__(self) -> None:
        self.turns = 0
        self.seen: list[Any] = []

    def bind_tools(self, tools: Any) -> "Model":
        self.tools = tools
        return self

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.seen.append(list(messages))
        self.turns += 1
        if self.turns == 1:
            return AIMessage(
                "",
                tool_calls=[
                    {"name": "search_registry", "args": {"names": ["Augmentn 1 g"]}, "id": "c1"}
                ],
            )
        return AIMessage(
            '{"medicines": [{"source_text": "Augmentn 1 g", "name": "AUGMENTIN 1 G TAB", '
            '"strength": "1 g", "form": "tablet"}]}'
        )


async def test_only_for_a_box_the_model_is_told_that_its_ingredient_is_no_other_medicine() -> None:
    # Real boxes, 2026-12-24: the strength and form of CLARA, a syrup, came back on a second line,
    # "Loratadine", and the line of the box, the only one the app shows, had none.
    told = {}
    for kind in ScanKind:
        model = Model()
        await LlmMedicineIdentifier(model).identify("Augmentn 1 g", kind, Finder())
        told[kind] = model.seen[0][0].content

    rule = "active ingredient printed with a trade name is the same medicine"
    assert {kind: rule in " ".join(prompt.split()) for kind, prompt in told.items()} == {
        ScanKind.BOX: True,
        ScanKind.PRESCRIPTION: False,
        ScanKind.SHELF: False,
    }


async def test_the_model_searches_the_registry_then_answers() -> None:
    model, finder = Model(), Finder()

    found = await LlmMedicineIdentifier(model).identify(
        "Augmentn 1 g\nBatch 1", ScanKind.BOX, finder
    )

    assert finder.queries == ["Augmentn 1 g"]
    assert found == [IdentifiedMedicine("Augmentn 1 g", "AUGMENTIN 1 G TAB", "1 g", "tablet")]
    tool_reply = model.seen[1][-1].content
    assert "AUGMENTIN 1 G TAB" in tool_reply
    assert "Batch 1" in model.seen[0][1].content  # the model got the whole text


async def test_after_the_last_search_round_the_answer_is_asked_without_tools() -> None:
    """A model that keeps searching gets its last question with no tools bound, so it can only
    answer (bound, it called one more search and the scan fell back to the plain search)."""

    class Searching:
        def __init__(self) -> None:
            self.unbound_calls = 0

        def bind_tools(self, tools: Any) -> "Bound":
            return Bound()

        async def ainvoke(self, messages: Any) -> AIMessage:
            self.unbound_calls += 1
            return AIMessage(
                '{"medicines": [{"source_text": "Augmentn 1 g", "name": "AUGMENTIN 1 G TAB"}]}'
            )

    class Bound:
        def __init__(self) -> None:
            self.turns = 0

        async def ainvoke(self, messages: Any) -> AIMessage:
            self.turns += 1
            call = {"name": "search_registry", "args": {"names": ["x"]}, "id": f"c{self.turns}"}
            return AIMessage("", tool_calls=[call])

    model = Searching()

    found = await LlmMedicineIdentifier(model).identify(
        "Augmentn 1 g", ScanKind.PRESCRIPTION, Finder()
    )

    assert found == [IdentifiedMedicine("Augmentn 1 g", "AUGMENTIN 1 G TAB", None, None)]
    assert model.unbound_calls == 1
