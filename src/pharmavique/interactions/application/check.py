"""Check a set of products: recorded interactions, duplicated ingredients, what cannot be judged."""

from collections.abc import Sequence
from itertools import combinations

from pharmavique.interactions.application.mentions import VEHICLES, FindMentions
from pharmavique.interactions.application.ports import (
    InteractionStore,
    LabelSections,
    MentionVerdicts,
)
from pharmavique.interactions.contracts.queries import (
    Finding,
    InteractionReport,
    ProductIngredients,
)
from pharmavique.interactions.domain.names import base_key, candidate_keys
from pharmavique.interactions.domain.severity import Severity

__all__ = ["VEHICLES", "CheckInteractions", "ProductIngredients"]

_KIND_RANK = {"interaction": 0, "label_mention": 1, "duplicate_ingredient": 2}
LABEL_SOURCE = "dailymed"

Entry = tuple[str, str, tuple[str, ...]]  # register number, registry name, candidate keys


class CheckInteractions:
    """`labels`, when given, is read for a pair the source has no record of because it lacks one
    of the two ingredients (evaluation 2026-12-03, root cause G). `verdicts`, when given, hides
    a label sentence a language model judged not to describe the two used together."""

    def __init__(
        self,
        store: InteractionStore,
        labels: LabelSections | None = None,
        verdicts: MentionVerdicts | None = None,
    ) -> None:
        self._store = store
        self._mentions = FindMentions(labels, verdicts) if labels is not None else None

    async def run(self, products: Sequence[ProductIngredients]) -> InteractionReport:
        entries = [
            (p.register_number, name, candidate_keys(name))
            for p in products
            for name in p.ingredients
        ]
        every_key = {key for _, _, keys in entries for key in keys}
        known = await self._store.known(every_key)
        records = await self._store.pairs_among(every_key)

        findings: list[Finding] = []
        seen: set[tuple[str, str, str, str]] = set()
        unrecorded: list[tuple[Entry, Entry]] = []
        for (reg_a, name_a, keys_a), (reg_b, name_b, keys_b) in combinations(entries, 2):
            if reg_a == reg_b:
                continue  # inside one combination product: intended
            if not (set(keys_a) & known and set(keys_b) & known):
                unrecorded.append(((reg_a, name_a, keys_a), (reg_b, name_b, keys_b)))
            for record in records:
                forward = record.ingredient_a in keys_a and record.ingredient_b in keys_b
                backward = record.ingredient_b in keys_a and record.ingredient_a in keys_b
                if not (forward or backward):
                    continue
                marker = (reg_a, reg_b, record.ingredient_a, record.ingredient_b)
                if marker in seen:
                    continue
                seen.add(marker)
                findings.append(
                    Finding(
                        "interaction",
                        record.severity.value,
                        (reg_a, reg_b),
                        (name_a, name_b),
                        record.source,
                    )
                )
            if base_key(name_a) and base_key(name_a) == base_key(name_b):
                findings.append(
                    Finding("duplicate_ingredient", None, (reg_a, reg_b), (name_a, name_b), None)
                )

        findings += await self._label_mentions(unrecorded)
        unmatched = tuple(
            dict.fromkeys(
                (register, name) for register, name, keys in entries if not set(keys) & known
            )
        )
        return InteractionReport(
            findings=tuple(sorted(findings, key=_order)),
            unmatched=unmatched,
            complete=False,
        )

    async def _label_mentions(self, pairs: list[tuple[Entry, Entry]]) -> list[Finding]:
        """For each pair, the first label of the two that names the other ingredient."""
        if self._mentions is None or not pairs:
            return []
        named = [
            ((name_a, keys_a), (name_b, keys_b))
            for (_, name_a, keys_a), (_, name_b, keys_b) in pairs
        ]
        found: list[Finding] = []
        for ((reg_a, name_a, _), (reg_b, name_b, _)), first in zip(
            pairs, await self._mentions.first(named), strict=True
        ):
            if first is not None:
                found.append(
                    Finding(
                        "label_mention",
                        None,
                        (reg_a, reg_b),
                        (name_a, name_b),
                        LABEL_SOURCE,
                        first.quote,
                        first.source_ref,
                    )
                )
        return found


def _order(finding: Finding) -> tuple[int, int, str, str]:
    severity = Severity.from_source(finding.severity or "")
    return (
        _KIND_RANK[finding.kind],
        -severity.rank,
        finding.registers[0],
        finding.registers[1],
    )
