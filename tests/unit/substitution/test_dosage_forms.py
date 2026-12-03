"""A dosage form is read into its parts (basic form, release, kind, container) from the words it is
written with, so a new wording of a known form needs no change (evaluation report 2026-12-03,
root cause D: 9,328 of 27,364 same-ingredient same-strength pairs differed only in how the form
was written, "Tablet" against "Film-coated tablet", and were all sent to a pharmacist)."""

import pytest

from pharmavique.substitution.domain.equivalence import Finding
from pharmavique.substitution.domain.forms import compare_forms, read_form, same_route


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Tablet", "Film-coated tablet"),
        ("Tablet", "Coated tablet"),
        ("Caplet", "Film-coated tablet"),
        ("Scored tablet", "Tablet"),
        ("Capsule", "Capsule, hard"),
        ("Prolonged-release tablet", "Extended-release tablet"),
        ("Prolonged-release tablet", "Prolonged-release film-coated tablet"),
        ("Gastro-resistant tablet", "Enteric-coated tablet"),
        ("Orodispersible tablet", "Tablet, orally disintegrating"),
        ("Eye drops, solution", "Ophthalmic solution"),
        ("powder for solution for injection", "Powder for solution for injection"),
        (
            "Solution for injection in pre-filled syringe",
            "solution for injection in pre-filled syringe",
        ),
    ],
)
def test_two_wordings_of_one_form_are_the_same(left: str, right: str) -> None:
    assert compare_forms(left, right) is Finding.SAME


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Tablet", "Prolonged-release tablet"),
        ("Film-coated tablet", "Gastro-resistant tablet"),
        ("Tablet", "Effervescent tablet"),
        ("Tablet", "Chewable tablet"),
        ("Tablet", "Orodispersible tablet"),
        ("Capsule, hard", "Prolonged-release capsule, hard"),
        ("Tablet", "Cream"),
        ("Solution for injection", "Solution for injection in pre-filled pen"),
        ("Solution for injection in pre-filled syringe", "Solution for injection in cartridge"),
    ],
)
def test_a_known_difference_in_release_kind_form_or_device_is_different(
    left: str, right: str
) -> None:
    assert compare_forms(left, right) is Finding.DIFFERENT


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Tablet", "Capsule"),  # two immediate-release oral forms: the pharmacist decides
        ("Capsule", "Capsule, soft"),
        ("Injection", "Solution for injection"),  # one does not say its state
        ("Solution for injection", "Powder for solution for injection"),
        ("Solution for injection", "Solution for injection/infusion"),
        ("Prolonged-release tablet", "Modified-release tablet"),
        ("Tablet", "Sealant matrix"),  # a word the reader does not know
        ("Tablet", None),
    ],
)
def test_anything_uncertain_is_unknown(left: str, right: str | None) -> None:
    assert compare_forms(left, right) is Finding.UNKNOWN


def test_a_form_with_a_word_the_reader_does_not_know_is_unread() -> None:
    assert read_form("Sealant matrix") is None
    assert read_form("Film-coated tablet") is not None


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Ocular use", "Ophthalmic use"),  # evaluation 2026-12-03: Optimol against Timoptol
        ("Intravenous, Subcutaneous", "Subcutaneous use and intravenous use"),
        ("Nasal use", "Intranasal use"),
        ("Hemodialysis", "Haemodialysis"),
    ],
)
def test_two_wordings_of_one_route_are_the_same(left: str, right: str) -> None:
    assert same_route(left, right)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("Intravenous use", "Intramuscular use"),
        ("Intravenous use", "Intramuscular and intravenous use"),
        ("Oral use", None),
        ("Intravenous bolus use", "Intravenous use"),
    ],
)
def test_another_route_or_one_unknown_is_not_the_same(left: str, right: str | None) -> None:
    assert not same_route(left, right)
