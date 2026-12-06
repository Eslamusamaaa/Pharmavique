"""Other names of the diseases MeDIC names, from MONDO (the Mondo Disease Ontology, Monarch
Initiative, CC BY 4.0).

MeDIC gives each contraindicated condition its ontology name and id; a label often says it in
other words ("narrow-angle glaucoma" for "angle-closure glaucoma"), so the row could not be
checked against its own text (evaluation 2026-12-03, root cause E). Only EXACT synonyms are kept:
a RELATED or NARROW one names another condition. An abbreviation is left out, because a few
letters are found inside other words. The OBO file (53 MB) stays on the machine; the table of the
synonyms of MeDIC's diseases is committed and loaded with the database.
"""

import re
from collections.abc import Collection, Iterable
from pathlib import Path

SOURCE = "mondo"
MONDO_PAGE = "https://mondo.monarchinitiative.org/"
MIN_LENGTH = 4
_EXACT = re.compile(r'^synonym: "(?P<name>[^"]+)" EXACT(?P<kind> [A-Z_]+)? \[')


def read_synonyms(
    lines: Iterable[str], wanted: Collection[str]
) -> tuple[str, dict[str, list[str]]]:
    """The file's data version, and for each wanted id its exact synonyms (lower case, sorted)."""
    version = ""
    found: dict[str, set[str]] = {}
    term: str | None = None
    in_term = False
    for raw in lines:
        line = raw.rstrip("\n")
        if line.startswith("data-version: ") and not version:
            version = line.removeprefix("data-version: ").strip()
        elif line.startswith("["):
            in_term, term = line == "[Term]", None
        elif in_term and line.startswith("id: "):
            term = line.removeprefix("id: ").strip()
        elif in_term and term is not None and term in wanted and (match := _EXACT.match(line)):
            name = " ".join(match["name"].lower().split())
            if match["kind"] != " ABBREVIATION" and len(name) >= MIN_LENGTH:
                found.setdefault(term, set()).add(name)
    return version, {term: sorted(names) for term, names in sorted(found.items())}


def write_synonym_table(path: Path, version: str, synonyms: dict[str, list[str]]) -> None:
    lines = [
        f"# MONDO {version}, exact synonyms of the diseases MeDIC names ({MONDO_PAGE}, CC BY 4.0)",
        "disease_id\tsynonym",
    ]
    lines += [f"{term}\t{name}" for term, names in sorted(synonyms.items()) for name in names]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def read_synonym_table(path: Path) -> tuple[str, list[tuple[str, str]]]:
    """The MONDO version the table was made from, and its (disease id, synonym) rows."""
    version, rows = "", []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# MONDO "):
            version = line.removeprefix("# MONDO ").split(",", 1)[0]
        elif line and not line.startswith(("#", "disease_id\t")):
            term, name = line.split("\t", 1)
            rows.append((term, name))
    return version, rows
