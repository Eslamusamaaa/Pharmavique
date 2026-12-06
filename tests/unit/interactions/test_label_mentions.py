"""Finding the sentence of a US label's interactions section that names another ingredient."""

from pharmavique.interactions.domain.label_mentions import mention

# the US label of dabigatran (DailyMed), drug interactions section, shortened
DABIGATRAN = (
    "7 DRUG INTERACTIONS • P-gp inducers: Avoid coadministration with dabigatran ( 5.5 ) "
    "7.1 Reduction of Risk of Stroke The concomitant use of dabigatran with P-gp inducers "
    "(e.g., rifampin) reduces exposure to dabigatran and should generally be avoided. "
    "No clinically significant interaction was seen with pantoprazole."
)


def test_the_sentence_naming_the_other_ingredient_is_quoted() -> None:
    found = mention([DABIGATRAN], ["rifampicin", "rifampin"])

    # a heading without a full stop stays with the sentence after it
    assert found is not None
    assert found.endswith(
        "The concomitant use of dabigatran with P-gp inducers (e.g., rifampin) reduces exposure "
        "to dabigatran and should generally be avoided."
    )


def test_a_name_inside_another_word_is_not_a_mention() -> None:
    assert mention(["Avoid use with ketoconazoles."], ["ketoconazole"]) is None
    assert mention(["See aminophylline."], ["aminophyllin"]) is None


def test_a_sentence_saying_there_is_no_interaction_is_not_a_mention() -> None:
    assert mention([DABIGATRAN], ["pantoprazole"]) is None


def test_a_short_name_is_not_looked_for() -> None:
    assert mention(["Iron (Fe) may be affected."], ["fe"]) is None


def test_a_long_sentence_is_cut_around_the_name() -> None:
    text = "Avoid " + "x " * 300 + "with warfarin because bleeding increases. " + "y " * 300 + "."

    found = mention([text], ["warfarin"])

    assert found is not None
    assert "warfarin" in found
    assert len(found) <= 400


def test_a_name_that_is_a_lab_value_or_a_drug_class_is_not_a_mention() -> None:
    # real label sentences: calcium, prothrombin and potassium named as a measure or a class
    assert (
        mention(["Digoxin, calcium channel blocker: increased risk of bradycardia."], ["calcium"])
        is None
    )
    assert (
        mention(["Aminoglycosides may lower serum calcium for long periods."], ["calcium"]) is None
    )
    assert mention(["Rare reports of increased prothrombin time."], ["prothrombin"]) is None
    assert mention(["Monitor potassium levels."], ["potassium"]) is None
    assert mention(["Calcium supplements reduce absorption."], ["calcium"]) is not None


def test_a_sentence_saying_no_dose_change_is_needed_is_not_a_mention() -> None:
    text = "No dose adjustment is needed for either drug: etravirine, omeprazole."

    assert mention([text], ["etravirine"]) is None


# Sample of 50 label mentions reviewed 2026-12-06: 12 were wrong. The sentences below are theirs.


def test_a_sentence_cut_between_two_stored_pieces_is_read_whole() -> None:
    # the stored label pieces overlap by up to 200 characters; a sentence across two of them was
    # quoted up to the cut and its "does not require a dose adjustment" was lost
    pieces = [
        "7.2 Dabigatran and P-gp inhibitors. The use of the P-gp inhibitors verapamil, amiodarone, "
        "quinidine, clarithromycin, and ticagrelor does not require a",
        "amiodarone, quinidine, clarithromycin, and ticagrelor does not require a dose adjustment "
        "of dabigatran. Ketoconazole increases exposure to dabigatran.",
    ]

    assert mention(pieces, ["amiodarone"]) is None
    assert mention(pieces, ["ketoconazole"]) == ("Ketoconazole increases exposure to dabigatran.")


def test_a_name_inside_both_pieces_is_quoted_once_from_the_whole_sentence() -> None:
    pieces = ["Avoid use with strong inhibitors such as", "inhibitors such as ritonavir in adults."]

    assert mention(pieces, ["ritonavir"]) == (
        "Avoid use with strong inhibitors such as ritonavir in adults."
    )


def test_other_ways_of_saying_no_dose_change_are_not_mentions() -> None:
    assert (
        mention(
            ["Etoposide, vinorelbine, paclitaxel, and docetaxel No dosage adjustment needed."],
            ["vinorelbine"],
        )
        is None
    )
    assert (
        mention(
            [
                "No dose adjustment is recommended when eltrombopag tablets is coadministered "
                "with lopinavir/ritonavir (LPV/RTV)."
            ],
            ["lopinavir"],
        )
        is None
    )


def test_a_name_that_is_part_of_another_term_is_not_a_mention() -> None:
    assert (
        mention(
            ["Concomitant use with calcium free phosphate binders decrease MPA systemic exposure."],
            ["calcium"],
        )
        is None
    )
    assert (
        mention(
            [
                "Phosphate-Binding Agents Since calcitriol also has an effect on phosphate "
                "transport, the dosage of phosphate-binding agents must be adjusted in accordance "
                "with the serum phosphate concentration."
            ],
            ["phosphate"],
        )
        is None
    )
    assert (
        mention(["Vigabatrin decreases alanine transaminase (ALT) plasma activity."], ["alanine"])
        is None
    )
    assert (
        mention(
            ["Do not perform radioactive iodine uptake studies for at least one week."], ["iodine"]
        )
        is None
    )


def test_a_salt_word_that_belongs_to_another_drugs_name_is_not_a_mention() -> None:
    assert (
        mention(
            [
                "Drugs such as rifampin may require that the dosage of Prednisolone Sodium "
                "Phosphate Oral Solution be increased."
            ],
            ["phosphate"],
        )
        is None
    )
    assert (
        mention(
            ["Fludarabine phosphate injection in combination with pentostatin is not recommended."],
            ["phosphate"],
        )
        is None
    )
    # the same words on their own are the medicine
    assert mention(["Antacids containing calcium reduce absorption."], ["calcium"]) is not None
    assert mention(["Sodium phosphate may lower calcium."], ["sodium phosphate"]) is not None


def test_a_study_that_found_no_interaction_is_not_a_mention() -> None:
    text = (
        "Administration of a single dose of ethinyloestradiol (50 mcg)/levonorgestrel (250 mcg) to "
        "6 women on valproate (200 mg BID) therapy for 2 months did not reveal any pharmacokinetic "
        "interaction."
    )

    assert mention([text], ["levonorgestrel"]) is None


# Second sample of 50 mentions reviewed 2026-12-06: three wrong ones follow a pattern a rule can
# tell without knowing any medicine.


def test_no_effect_on_another_drug_is_not_a_mention() -> None:
    sentence = (
        "There was no effect on neostigmine action on rocuronium reversal by cefuroxime, "
        "metronidazole, cefuroxime or metronidazole."
    )

    assert mention([sentence], ["rocuronium"]) is None


def test_a_laboratory_test_is_not_a_mention() -> None:
    sentence = (
        "7.6 Interference with Laboratory Tests High concentrations of mannitol can cause false "
        "low results for inorganic phosphorus blood concentrations when an assay based on the "
        "conversion of phosphate (orthophosphate) to the phosphomolybdate complex is used."
    )

    assert mention([sentence], ["phosphate"]) is None


def test_ions_of_a_mineral_are_not_the_medicine() -> None:
    sentence = (
        "Inhalation anesthetics: Animal experiments have shown that inhalation anesthetics depress "
        "cardiovascular activity by decreasing the inward movement of calcium ions."
    )

    assert mention([sentence], ["calcium"]) is None
    assert mention(["Avoid use with calcium supplements."], ["calcium"]) is not None
