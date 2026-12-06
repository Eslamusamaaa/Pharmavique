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
