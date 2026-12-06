"""Which US label names the other ingredient of a pair, for the pairs the interaction source lacks.

Used by the interaction check and by `interactions-judge-mentions`, which asks a language model
about every mention in the registry. A sample of 50 reviewed 2026-12-06 had 3 mentions no rule can
tell from an interaction ("can be started after discontinuation of glatiramer", a test result, an
example given for other drugs); the model's `no` hides such a sentence, and only that sentence.
"""

from collections.abc import Sequence

from pharmavique.interactions.application.ports import LabelSections, MentionVerdicts
from pharmavique.interactions.domain.label_mentions import mention, quote_id
from pharmavique.interactions.domain.names import base_key
from pharmavique.interactions.domain.records import LabelMention, LabelSection

# Solvents and infusion bases: a label names them as things ("an ice water bath", "dilute in
# dextrose"), not as medicines that act with it, so they are not looked for.
VEHICLES = frozenset({"water", "dextrose", "sodium chloride"})

Named = tuple[str, tuple[str, ...]]  # a registry ingredient name and its candidate keys


class FindMentions:
    def __init__(self, labels: LabelSections, verdicts: MentionVerdicts | None = None) -> None:
        self._labels = labels
        self._verdicts = verdicts

    async def first(self, pairs: Sequence[tuple[Named, Named]]) -> list[LabelMention | None]:
        """For each pair, the first mention of the two labels (the first ingredient's label first)
        that a language model has not rejected, or None."""
        found = await self.every(pairs)
        if self._verdicts is None:
            return [both[0] if both else None for both in found]
        asked = {(m.label_key, m.other_key, quote_id(m.quote)) for both in found for m in both}
        rejected = await self._verdicts.rejected(asked) if asked else set()
        return [
            next(
                (m for m in both if (m.label_key, m.other_key, quote_id(m.quote)) not in rejected),
                None,
            )
            for both in found
        ]

    async def every(self, pairs: Sequence[tuple[Named, Named]]) -> list[list[LabelMention]]:
        """For each pair, the mention in each of the two labels that has one, in order."""
        # labels are stored under the key of the registry's own spelling ("torsemide"), which
        # may differ from the source's spelling the name resolves to ("torasemide")
        keys = {key for pair in pairs for name, own in pair for key in (base_key(name), *own)}
        sections = await self._labels.interaction_sections(keys - {""}) if pairs else {}
        found: list[list[LabelMention]] = []
        for (name_a, keys_a), (name_b, keys_b) in pairs:
            both: list[LabelMention] = []
            if not _same_or_vehicle(name_a, name_b):
                for own, own_keys, other, other_keys in (
                    (name_a, keys_a, name_b, keys_b),
                    (name_b, keys_b, name_a, keys_a),
                ):
                    stored = _section(sections, own, own_keys)
                    if stored is None:
                        continue
                    key, section = stored
                    quote = mention(section.texts, other_keys)
                    if quote:
                        both.append(LabelMention(key, base_key(other), quote, section.source_ref))
            found.append(both)
        return found


def _same_or_vehicle(name_a: str, name_b: str) -> bool:
    key_a, key_b = base_key(name_a), base_key(name_b)
    if VEHICLES & {key_a, key_b}:
        return True
    words_a, words_b = set(key_a.split()), set(key_b.split())
    # one name inside the other: the same substance ("calcium chloride" and "calcium")
    return words_a <= words_b or words_b <= words_a


def _section(
    sections: dict[str, LabelSection], name: str, keys: tuple[str, ...]
) -> tuple[str, LabelSection] | None:
    return next(((k, sections[k]) for k in (base_key(name), *keys) if k in sections), None)
