"""Dosage forms read into their parts, after the EDQM Standard Terms model.

A registry form is written in words: "Prolonged-release film-coated tablet", "Capsule, hard",
"Solution for injection in pre-filled pen". Each word belongs to one part:

- the basic form (tablet, capsule, solution, cream, ...);
- the release (immediate unless a word says prolonged, modified or delayed);
- the kind (orodispersible, effervescent, chewable, ...), which changes how it is taken;
- the site (eye, nasal, vaginal, ...) and the use (injection, infusion);
- the container or device (pre-filled syringe, pen, cartridge, ...);
- the shell (a soft capsule).

Words that do not change the form ("film-coated", "scored", "hard" for a capsule) are ignored.
A form with any word not listed here is not read, and is a pharmacist's call. So a new wording of
known words needs no change, and a new word is never guessed (evaluation report 2026-12-03, root
cause D). Which forms count as one is a pharmaceutical rule: docs/DOSAGE_FORMS.md lists how every
registry form reads, for a pharmacist to review.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from pharmavique.substitution.domain.equivalence import Finding


class Part(StrEnum):
    BASIC = "basic"
    RELEASE = "release"
    KIND = "kind"
    SITE = "site"
    USE = "use"
    CONTAINER = "container"
    SHELL = "shell"


# Phrases first: each becomes one word, or nothing.
_PHRASES = (
    ("orally disintegrating", "orodispersible"),
    ("prolonged-release", "prolonged"),
    ("extended-release", "prolonged"),
    ("sustained-release", "prolonged"),
    ("controlled-release", "prolonged"),
    ("modified-release", "modified"),
    ("delayed-release", "delayed"),
    ("gastro-resistant", "delayed"),
    ("enteric-coated", "delayed"),
    ("film-coated", ""),
    ("pre-filled syringe", "syringe"),
    ("pre-filled pen", "pen"),
    ("single-dose container", "single-dose"),
    ("peritoneal dialysis", "dialysis"),
    ("delivery system", "system"),
    ("chewing-gum", "gum"),
)
_WORDS: dict[str, tuple[Part, str] | None] = {
    # basic forms
    **{w: (Part.BASIC, w) for w in (
        "tablet", "capsule", "granules", "powder", "solution", "suspension", "emulsion",
        "dispersion", "syrup", "drops", "cream", "ointment", "gel", "lotion", "spray", "patch",
        "plaster", "suppository", "pessary", "lozenge", "film", "foam", "shampoo", "implant",
        "enema", "liquid", "concentrate", "lyophilisate", "solvent", "diluent", "mouthwash",
        "gum", "vapour", "system",
    )},
    "caplet": (Part.BASIC, "tablet"),
    "lyophilized": (Part.BASIC, "lyophilisate"),
    # release
    "prolonged": (Part.RELEASE, "prolonged"),
    "modified": (Part.RELEASE, "modified"),
    "delayed": (Part.RELEASE, "delayed"),
    # kind
    **{w: (Part.KIND, w) for w in (
        "orodispersible", "dispersible", "effervescent", "chewable", "soluble", "sublingual",
        "pressurised",
    )},
    # site
    **{w: (Part.SITE, w) for w in (
        "oral", "eye", "ear", "nasal", "cutaneous", "transdermal", "vaginal", "rectal",
        "inhalation", "nebuliser", "scalp", "oromucosal", "intrauterine", "intravitreal",
        "intravesical", "endotracheopulmonary", "gastroenteral", "irrigation", "dialysis",
        "haemodialysis", "haemofiltration", "instillation",
    )},
    "ophthalmic": (Part.SITE, "eye"),
    "nose": (Part.SITE, "nasal"),
    # use
    "injection": (Part.USE, "injection"),
    "infusion": (Part.USE, "infusion"),
    # container or device
    **{w: (Part.CONTAINER, w) for w in (
        "syringe", "pen", "cartridge", "single-dose", "sachet", "applicator", "pre-dispensed",
    )},
    # shell
    "soft": (Part.SHELL, "soft"),
    # words that do not change the form
    **dict.fromkeys((
        "for", "and", "in", "use", "hard", "coated", "scored", "intravenous", "parenteral",
        "sterile", "white", "medicated",
    )),
}  # fmt: skip
_SPLIT = re.compile(r"[\s,/()]+")
# Basic forms close enough that a different one is a pharmacist's call, not "different".
_GROUPS = (
    frozenset({"tablet", "capsule"}),
    frozenset({"solution", "suspension", "emulsion", "dispersion", "syrup", "drops", "liquid"}),
    frozenset({"cream", "ointment", "gel", "lotion"}),
)
_LIQUIDS = frozenset({"solution", "suspension", "emulsion"})


@dataclass(frozen=True, slots=True)
class DosageForm:
    parts: frozenset[tuple[Part, str]]

    def values(self, part: Part) -> frozenset[str]:
        return frozenset(value for kind, value in self.parts if kind is part)

    def release(self) -> str:
        return next(iter(self.values(Part.RELEASE)), "immediate")


def read_form(text: str | None) -> DosageForm | None:
    """The parts of a written form; None when it is empty or holds a word not listed here."""
    if not text:
        return None
    lowered = " ".join(text.lower().replace("\\n", " ").split())
    for phrase, word in _PHRASES:
        lowered = lowered.replace(phrase, word)
    parts: set[tuple[Part, str]] = set()
    for word in _SPLIT.split(lowered):
        if not word:
            continue
        if word not in _WORDS:
            return None
        part = _WORDS[word]
        if part is not None:
            parts.add(part)
    if not parts:
        return None
    basics = {value for kind, value in parts if kind is Part.BASIC}
    if basics & _LIQUIDS:
        parts.discard((Part.BASIC, "drops"))  # "eye drops, solution" is an eye solution
    if len({value for kind, value in parts if kind is Part.RELEASE}) > 1:
        return None
    return DosageForm(frozenset(parts))


def _different_basics(a: frozenset[str], b: frozenset[str]) -> bool:
    if not a or not b or a & b:
        return False
    return not any(a <= group and b <= group for group in _GROUPS)


def compare_forms(a: str | None, b: str | None) -> Finding:
    """SAME when both read into the same parts; DIFFERENT on a known difference (release, kind,
    container, site, or unrelated basic forms); UNKNOWN for anything else."""
    left, right = read_form(a), read_form(b)
    if left is None or right is None:
        return Finding.UNKNOWN
    if left == right:
        return Finding.SAME
    releases = {left.release(), right.release()}
    if len(releases) > 1 and releases != {"prolonged", "modified"}:
        return Finding.DIFFERENT  # "modified" may be prolonged: a pharmacist's call
    for part in (Part.KIND, Part.CONTAINER):
        if left.values(part) != right.values(part):
            return Finding.DIFFERENT
    sites = (left.values(Part.SITE), right.values(Part.SITE))
    if all(sites) and not sites[0] & sites[1]:
        return Finding.DIFFERENT
    if _different_basics(left.values(Part.BASIC), right.values(Part.BASIC)):
        return Finding.DIFFERENT
    return Finding.UNKNOWN


# Routes are standard terms too, written in more than one way: "Ocular use" and "Ophthalmic use".
_ROUTE_SYNONYMS = {
    "ophthalmic": "ocular",
    "intranasal": "nasal",
    "hemodialysis": "haemodialysis",
}
_ROUTE_SPLIT = re.compile(r"\s*(?:,|/|\band\b)\s*")
_ROUTE_FILLER = re.compile(r"\b(?:use|only)\b")


def read_route(text: str | None) -> frozenset[str] | None:
    """The routes a text names, each in one wording; None when it names none."""
    if not text:
        return None
    routes = set()
    for piece in _ROUTE_SPLIT.split(_ROUTE_FILLER.sub(" ", text.lower())):
        words = [_ROUTE_SYNONYMS.get(word, word) for word in piece.split()]
        if words:
            routes.add(" ".join(words))
    return frozenset(routes) or None


def same_route(a: str | None, b: str | None) -> bool:
    """Both name the same routes, however written; both unknown counts as the same, one unknown
    as different."""
    if a is None and b is None:
        return True
    left, right = read_route(a), read_route(b)
    return left is not None and left == right
