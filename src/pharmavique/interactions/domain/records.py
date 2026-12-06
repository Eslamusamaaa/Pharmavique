"""One recorded interaction between two ingredients, as an interaction source states it."""

from dataclasses import dataclass

from pharmavique.interactions.domain.severity import Severity


@dataclass(frozen=True, slots=True)
class InteractionRecord:
    ingredient_a: str  # normalized key; always sorts before ingredient_b
    ingredient_b: str
    severity: Severity
    source: str  # for example "ddinter-2.0"

    def __post_init__(self) -> None:
        if self.ingredient_a > self.ingredient_b:
            raise ValueError("ingredient_a must sort before ingredient_b")


@dataclass(frozen=True, slots=True)
class ContraindicationRecord:
    """A disease or condition a drug's label says it must not be used with."""

    ingredient: str  # normalized key (see `names.base_key`)
    disease: str  # the source's normalized disease name, lower case
    disease_id: str  # the source's ontology id, for example "MONDO:0002476"; may be empty
    text: str  # the label text it came from
    source: str  # for example "medic"
    # other names of the disease, from its ontology id (MONDO's exact synonyms): a label may say
    # "narrow-angle glaucoma" for MeDIC's "angle-closure glaucoma"
    synonyms: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LabelSection:
    """The drug-interactions section of an ingredient's US label, as stored with its source."""

    key: str  # the ingredient's base key (see `names.base_key`)
    title: str
    texts: tuple[str, ...]  # the section, in the pieces it is stored in
    source_ref: str  # the DailyMed page of the label


@dataclass(frozen=True, slots=True)
class LabelMention:
    """A sentence of one ingredient's US label that names another ingredient."""

    label_key: str  # the key the label is stored under
    other_key: str  # the base key of the ingredient it names
    quote: str  # the sentence, as written
    source_ref: str  # the DailyMed page of the label


@dataclass(frozen=True, slots=True)
class MentionVerdict:
    """A language model's answer to "does this sentence describe the two used together?" for one
    sentence: `yes`, `no` or `unclear`. It holds only for the sentence it was given (`quote_id`)."""

    label_key: str
    other_key: str
    quote_id: str
    verdict: str
