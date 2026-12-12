"""A medicine the registry does not have is looked up by its brand part in the documents."""

from typing import Any, cast

from pharmavique.bootstrap.assistant_facts import ContractDrugFacts
from pharmavique.knowledge.domain.retrieval import Passage


class Passages:
    def __init__(self) -> None:
        self.names: list[str] = []

    async def named(self, name: str, limit: int = 6) -> list[Passage]:
        self.names.append(name)
        return [
            Passage(
                chunk_id="c1",
                list_name="us-labels",
                title="RASAGILINE MESYLATE: indications and usage",
                text="AZILECT (rasagiline tablets) is indicated for Parkinson's disease.",
                source_ref="https://dailymed.nlm.nih.gov/x",
                published=None,
                register_numbers=(),
                ocr=False,
            )
        ][:limit]


async def test_the_strength_and_form_words_are_left_out_of_the_name_looked_up() -> None:
    passages = Passages()
    nothing = cast(Any, None)
    facts = ContractDrugFacts(nothing, nothing, nothing, nothing, cast(Any, passages))

    found = await facts.documents_naming("Azilect 1 mg tablets", 3)

    assert passages.names == ["Azilect"]
    assert found == [
        {
            "chunk_id": "c1",
            "list": "us-labels",
            "title": "RASAGILINE MESYLATE: indications and usage",
            "text": "AZILECT (rasagiline tablets) is indicated for Parkinson's disease.",
            "source_ref": "https://dailymed.nlm.nih.gov/x",
            "published": None,
            "trust": "official",
            "fetched_at": None,
        }
    ]
