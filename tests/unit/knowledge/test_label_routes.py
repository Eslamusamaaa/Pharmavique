"""Which way a registered product is used, read from the dosage form the registry writes, so the US
label of the same use is chosen (2026-12: eye drops took the label of an injection, a vitamin the
label of an eye procedure, because one label stood for every product of an ingredient)."""

import pytest

from pharmavique.knowledge.domain.label_routes import route_group


@pytest.mark.parametrize(
    ("form", "group"),
    [
        ("Film-coated tablet", "oral"),
        ("Capsule, hard", "oral"),
        ("Syrup", "oral"),
        ("Oral lyophilisate", "oral"),
        ("Lozenge", "oral"),
        ("Eye drops, solution", "eye"),
        ("Eye ointment", "eye"),
        ("Ophthalmic solution", "eye"),
        ("Ear/eye drops, solution", "eye"),
        ("Ear drops", "ear"),
        ("Nasal spray, suspension", "nose"),
        ("Pressurised inhalation, suspension", "inhalation"),
        ("Nebuliser solution", "inhalation"),
        ("Solution for injection in pre-filled pen", "injection"),
        ("Concentrate for solution for infusion", "injection"),
        ("Gel for injection", "injection"),
        ("Implant", "injection"),
        ("Cream", "skin"),
        ("Gel", "skin"),
        ("Transdermal patch", "skin"),
        ("Shampoo", "skin"),
        ("Suppository", "rectal"),
        ("Rectal ointment", "rectal"),
        ("Vaginal cream", "vaginal"),
        ("Pessary", "vaginal"),
        ("Mouthwash", "mouth"),
        ("Solution for peritoneal dialysis", "dialysis"),
        ("Solution for haemodialysis", "dialysis"),
        ("Irrigation solution", "irrigation"),
    ],
)
def test_a_dosage_form_names_the_way_the_product_is_used(form: str, group: str) -> None:
    assert route_group(form) == group


@pytest.mark.parametrize("form", ["Solution", "Suspension", "Drops", "Spray", "Powder", None, ""])
def test_a_form_that_does_not_say_how_it_is_used_has_no_group(form: str | None) -> None:
    assert route_group(form) is None
