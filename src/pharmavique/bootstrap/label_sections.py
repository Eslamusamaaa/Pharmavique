"""The interactions context's US label sections, read from the knowledge context's stored labels.

Both are wired here, the only place that knows every context: `interactions` asks for the
drug-interactions section of an ingredient key, `knowledge` holds the labels as chunks.
"""

from collections.abc import Collection

from pharmavique.interactions.domain.records import LabelSection
from pharmavique.knowledge.infrastructure.postgres import PostgresLabelSections

LABELS_LIST = "us-labels"
FIELD = "drug_interactions"


class KnowledgeLabelSections:
    def __init__(self, labels: PostgresLabelSections) -> None:
        self._labels = labels

    async def interaction_sections(self, keys: Collection[str]) -> dict[str, LabelSection]:
        found = await self._labels.sections(LABELS_LIST, FIELD, keys)
        return {
            key: LabelSection(key, title, texts, ref) for key, (title, texts, ref) in found.items()
        }
