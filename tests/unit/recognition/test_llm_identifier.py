"""The identifying model: it is asked once and answers JSON that is read strictly."""

from typing import Any

import pytest
from langchain_core.messages import AIMessage

from pharmavique.recognition.domain.scans import IdentifiedMedicine, ScanKind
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


class Model:
    """Answers at once. A tool offered to it is a failure of the test."""

    def __init__(self) -> None:
        self.seen: list[Any] = []

    def bind_tools(self, tools: Any) -> "Model":
        raise AssertionError("the model was offered a tool")

    async def ainvoke(self, messages: Any) -> AIMessage:
        self.seen.append(list(messages))
        return AIMessage(
            '{"medicines": [{"source_text": "Augmentn 1 g", "name": "Augmentn", '
            '"strength": "1 g", "form": "tablet"}]}'
        )


async def test_the_model_gets_the_whole_text_and_is_asked_once_with_no_tool() -> None:
    # It had a registry search. Told to keep every name as read, it could only waste it: 23 of 31
    # requests to one model failed because it called a tool named "JSON" (2026-12-24).
    model = Model()

    found = await LlmMedicineIdentifier(model).identify(
        "Augmentn 1 g\nBatch 1", ScanKind.PRESCRIPTION
    )

    assert found == [IdentifiedMedicine("Augmentn 1 g", "Augmentn", "1 g", "tablet")]
    ((_, asked),) = model.seen
    assert "Augmentn 1 g\nBatch 1" in asked.content


async def test_only_for_a_box_the_model_is_told_that_its_ingredient_is_no_other_medicine() -> None:
    # Real boxes, 2026-12-24: the strength and form of CLARA, a syrup, came back on a second line,
    # "Loratadine", and the line of the box, the only one the app shows, had none.
    told = {}
    for kind in ScanKind:
        model = Model()
        await LlmMedicineIdentifier(model).identify("Augmentn 1 g", kind)
        told[kind] = model.seen[0][0].content

    rule = "active ingredient printed with a trade name is the same medicine"
    assert {kind: rule in " ".join(prompt.split()) for kind, prompt in told.items()} == {
        ScanKind.BOX: True,
        ScanKind.PRESCRIPTION: False,
        ScanKind.SHELF: False,
    }
