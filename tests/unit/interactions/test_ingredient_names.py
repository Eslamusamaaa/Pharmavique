"""Matching our registry's ingredient names to the names an interaction source uses."""

import pytest

from pharmavique.interactions.domain.names import base_key, candidate_keys


@pytest.mark.parametrize(
    ("registry_name", "expected_first"),
    [
        ("AMLODIPINE BESILATE", "amlodipine besilate"),
        ("  Losartan   Potassium ", "losartan potassium"),
        ("DL-ALPHA TOCOFERIL ACETATE", "dl alpha tocoferil acetate"),
    ],
)
def test_the_first_candidate_is_the_name_as_written_but_normalized(
    registry_name: str, expected_first: str
) -> None:
    assert candidate_keys(registry_name)[0] == expected_first


@pytest.mark.parametrize(
    ("registry_name", "base"),
    [
        ("AMLODIPINE BESILATE", "amlodipine"),
        ("METFORMIN HYDROCHLORIDE", "metformin"),
        ("LOSARTAN POTASSIUM", "losartan"),
        ("MORPHINE SULFATE", "morphine"),
        ("OLMESARTAN MEDOXOMIL", "olmesartan"),
        ("CEFUROXIME AXETIL", "cefuroxime"),
        ("DABIGATRAN ETEXILATE", "dabigatran"),
        ("MOMETASONE FUROATE", "mometasone"),
        ("PYRIDOXINE (VITAMIN B6)", "pyridoxine"),
        ("PARACETAMOL", "acetaminophen"),
        ("CEFALEXIN", "cephalexin"),
        ("COLECALCIFEROL", "cholecalciferol"),
        ("SODIUM CHLORIDE", "sodium chloride"),  # a bare anion is no drug name
        ("POTASSIUM CHLORIDE", "potassium chloride"),
        ("CALCIUM CHLORIDE", "calcium chloride"),
        ("PERINDOPRIL ARGININE", "perindopril"),
        ("PERINDOPRIL ERBUMINE", "perindopril"),
        ("DICLOFENAC DIETHYLAMINE", "diclofenac"),
        ("EDOXABAN TOSILATE", "edoxaban"),
        ("LISDEXAMFETAMINE DIMESILATE", "lisdexamfetamine"),
        ("LISDEXAMFETAMINE DIMESYLATE", "lisdexamfetamine"),
        ("GADOTERATE MEGLUMINE", "gadoterate"),
        ("ARGININE", "arginine"),  # an amino acid on its own is not a salt
        ("SALBUTAMOL", "albuterol"),
        ("GLUCOSE", "dextrose"),
        ("ACETYLSALICYLIC ACID", "aspirin"),
        ("MESALAZINE", "mesalamine"),
        ("ISOPRENALINE", "isoproterenol"),
        ("HYDROXYCARBAMIDE", "hydroxyurea"),
        ("LEUPRORELIN", "leuprolide"),
        ("PHYTOMENADIONE", "phytonadione"),
        ("NORETHISTERONE", "norethindrone"),
        ("CLOMIFENE", "clomiphene"),
        ("CROMOGLICATE", "cromolyn"),
        ("ALENDRONIC ACID", "alendronate"),
        ("CALCIUM FOLINATE", "leucovorin"),
        ("PHENOXYMETHYLPENICILLIN", "penicillin v"),
        # registry spellings the interaction source does not know (2026-12-06): misspellings
        # and other names of the same medicine, each checked against its product
        ("Ciprofloxacine", "ciprofloxacin"),
        ("DROSPINENONE", "drospirenone"),
        ("FORMTEROL", "formoterol"),
        ("PROGUNAIL", "proguanil"),
        ("ORPHENANDRINE CITRATE", "orphenadrine"),
        ("LEVOCITRIZINE", "levocetirizine"),
        ("GINKO BILOBA", "ginkgo biloba"),
        ("SIMETICONE", "simethicone"),
        ("MENOTROPHIN", "menotropins"),
        ("BENZTROPINE", "benzatropine"),
        ("CYCLOSPORIN", "cyclosporine"),
        ("MECLOZINE", "meclizine"),
        ("SOMATROPIN", "somatotropin"),
        ("TORSEMIDE", "torasemide"),
        ("HUMAN CYTOMEGALOVIRUS IMMUNOGLOBULIN", "human cytomegalovirus immune globulin"),
    ],
)
def test_salts_esters_and_inn_spellings_resolve_to_the_name_sources_use(
    registry_name: str, base: str
) -> None:
    assert base_key(registry_name) == base


def test_every_spelling_to_try_is_offered_once_and_in_order() -> None:
    keys = candidate_keys("PARACETAMOL")

    assert keys == ("paracetamol", "acetaminophen")
    assert len(keys) == len(set(keys))


def test_an_empty_name_has_no_candidates() -> None:
    assert candidate_keys("  ") == ()
    assert base_key("") == ""
