"""Reading the exact synonyms of the diseases MeDIC names from MONDO's OBO file."""

from pathlib import Path

from pharmavique.interactions.infrastructure.mondo import (
    read_synonym_table,
    read_synonyms,
    write_synonym_table,
)

OBO = """format-version: 1.2
data-version: releases/2026-12-01

[Term]
id: MONDO:0001744
name: angle-closure glaucoma
synonym: "narrow-angle glaucoma" EXACT []
synonym: "Narrow Angle Glaucoma" EXACT [NCIT:C9999]
synonym: "PACG" EXACT ABBREVIATION []
synonym: "closed-angle glaucoma" RELATED []
synonym: "glaucoma, angle-closure, primary" NARROW []

[Term]
id: MONDO:0005009
name: congestive heart failure
synonym: "cardiac failure congestive" EXACT []

[Typedef]
id: part_of
name: part of
synonym: "part of" EXACT []
"""


def test_only_exact_synonyms_of_the_wanted_diseases_are_read_in_lower_case() -> None:
    version, synonyms = read_synonyms(OBO.splitlines(), {"MONDO:0001744", "MONDO:9"})

    assert version == "releases/2026-12-01"
    assert synonyms == {"MONDO:0001744": ["narrow angle glaucoma", "narrow-angle glaucoma"]}


def test_the_table_reads_back_what_was_written(tmp_path: Path) -> None:
    path = tmp_path / "synonyms.tsv"
    write_synonym_table(path, "releases/2026-12-01", {"MONDO:1": ["cardiac failure"]})

    assert read_synonym_table(path) == ("releases/2026-12-01", [("MONDO:1", "cardiac failure")])
