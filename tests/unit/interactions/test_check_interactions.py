"""Checking a set of products for interactions, duplicates and ingredients we cannot judge."""

from collections.abc import Collection

from pharmavique.interactions.application.check import CheckInteractions, ProductIngredients
from pharmavique.interactions.domain.label_mentions import quote_id
from pharmavique.interactions.domain.records import InteractionRecord, LabelSection
from pharmavique.interactions.domain.severity import Severity


class FakeStore:
    def __init__(self, *records: InteractionRecord) -> None:
        self.records = records

    async def known(self, keys: Collection[str]) -> set[str]:
        wanted = set(keys)
        known = {r.ingredient_a for r in self.records} | {r.ingredient_b for r in self.records}
        return known & wanted

    async def pairs_among(self, keys: Collection[str]) -> list[InteractionRecord]:
        wanted = set(keys)
        return [r for r in self.records if {r.ingredient_a, r.ingredient_b} <= wanted]


WARFARIN_ASPIRIN = InteractionRecord("aspirin", "warfarin", Severity.MAJOR, "ddinter-2.0")


def product(register: str, *ingredients: str) -> ProductIngredients:
    return ProductIngredients(register, f"drug {register}", tuple(ingredients))


async def test_a_recorded_pair_across_two_products_is_reported_with_its_source() -> None:
    check = CheckInteractions(FakeStore(WARFARIN_ASPIRIN))

    report = await check.run([product("1", "WARFARIN SODIUM"), product("2", "ASPIRIN")])

    assert [(f.kind, f.severity, f.registers) for f in report.findings] == [
        ("interaction", "major", ("1", "2"))
    ]
    assert report.findings[0].source == "ddinter-2.0"
    assert report.findings[0].ingredients == ("WARFARIN SODIUM", "ASPIRIN")


async def test_two_products_with_the_same_ingredient_are_a_duplicate() -> None:
    report = await CheckInteractions(FakeStore()).run(
        [product("1", "PARACETAMOL"), product("2", "PARACETAMOL")]
    )

    assert [(f.kind, f.severity, f.registers) for f in report.findings] == [
        ("duplicate_ingredient", None, ("1", "2"))
    ]


async def test_salt_and_base_names_count_as_the_same_ingredient_for_duplicates() -> None:
    report = await CheckInteractions(FakeStore()).run(
        [product("1", "METFORMIN HYDROCHLORIDE"), product("2", "METFORMIN")]
    )

    assert [f.kind for f in report.findings] == ["duplicate_ingredient"]


async def test_ingredients_the_source_does_not_know_are_listed_not_called_safe() -> None:
    report = await CheckInteractions(FakeStore(WARFARIN_ASPIRIN)).run(
        [product("1", "WARFARIN"), product("2", "ZZZ-NEW-MOLECULE")]
    )

    assert report.findings == ()
    assert report.unmatched == (("2", "ZZZ-NEW-MOLECULE"),)


async def test_pairs_inside_one_combination_product_are_not_reported() -> None:
    report = await CheckInteractions(FakeStore(WARFARIN_ASPIRIN)).run(
        [product("1", "WARFARIN", "ASPIRIN")]
    )

    assert report.findings == ()


async def test_the_same_pair_is_reported_once_even_if_two_products_repeat_an_ingredient() -> None:
    report = await CheckInteractions(FakeStore(WARFARIN_ASPIRIN)).run(
        [product("1", "WARFARIN"), product("2", "ASPIRIN"), product("3", "ASPIRIN")]
    )

    pairs = sorted(f.registers for f in report.findings if f.kind == "interaction")
    assert pairs == [("1", "2"), ("1", "3")]


async def test_findings_come_most_severe_first_and_the_report_says_it_is_not_a_safety_verdict() -> (
    None
):
    store = FakeStore(
        InteractionRecord("a", "b", Severity.MINOR, "ddinter-2.0"),
        InteractionRecord("a", "c", Severity.MAJOR, "ddinter-2.0"),
    )

    report = await CheckInteractions(store).run(
        [product("1", "A"), product("2", "B"), product("3", "C")]
    )

    assert [f.severity for f in report.findings] == ["major", "minor"]
    assert report.complete is False  # absence of a finding is never "safe"


class FakeLabels:
    def __init__(self, sections: dict[str, LabelSection]) -> None:
        self.sections = sections
        self.asked: list[set[str]] = []

    async def interaction_sections(self, keys: Collection[str]) -> dict[str, LabelSection]:
        self.asked.append(set(keys))
        return {k: v for k, v in self.sections.items() if k in keys}


DABIGATRAN_LABEL = LabelSection(
    "dabigatran",
    "DABIGATRAN ETEXILATE: drug interactions (US label for oral use, DailyMed)",
    (
        "The concomitant use of dabigatran with P-gp inducers (e.g., rifampin) reduces exposure "
        "to dabigatran and should generally be avoided.",
    ),
    "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=27e95caf",
)


async def test_an_ingredient_the_source_lacks_is_read_in_its_us_label() -> None:
    # evaluation 2026-12-03, root cause G: DDInter has no record of dabigatran, so a combination
    # with rifampicin came back as "not covered"; its US label names it
    check = CheckInteractions(
        FakeStore(WARFARIN_ASPIRIN), FakeLabels({"dabigatran": DABIGATRAN_LABEL})
    )

    report = await check.run([product("1", "DABIGATRAN ETEXILATE"), product("2", "RIFAMPICIN")])

    [finding] = report.findings
    assert (finding.kind, finding.severity, finding.registers) == (
        "label_mention",
        None,
        ("1", "2"),
    )
    assert finding.source == "dailymed"
    assert finding.quote is not None
    assert "rifampin" in finding.quote
    assert finding.source_ref == DABIGATRAN_LABEL.source_ref
    assert ("1", "DABIGATRAN ETEXILATE") in report.unmatched  # DDInter still cannot grade it


async def test_the_other_ingredients_label_is_read_too() -> None:
    warfarin = LabelSection(
        "warfarin", "WARFARIN: drug interactions", ("Dabigatran increases the bleeding risk.",), "u"
    )
    check = CheckInteractions(FakeStore(WARFARIN_ASPIRIN), FakeLabels({"warfarin": warfarin}))

    report = await check.run([product("1", "DABIGATRAN ETEXILATE"), product("2", "WARFARIN")])

    assert [(f.kind, f.quote) for f in report.findings] == [
        ("label_mention", "Dabigatran increases the bleeding risk.")
    ]


async def test_labels_are_not_read_when_the_source_has_both_ingredients() -> None:
    labels = FakeLabels({})
    check = CheckInteractions(FakeStore(WARFARIN_ASPIRIN), labels)

    await check.run([product("1", "WARFARIN"), product("2", "ASPIRIN")])

    assert labels.asked == []


async def test_a_label_that_does_not_name_the_other_ingredient_adds_nothing() -> None:
    check = CheckInteractions(
        FakeStore(WARFARIN_ASPIRIN), FakeLabels({"dabigatran": DABIGATRAN_LABEL})
    )

    report = await check.run([product("1", "DABIGATRAN ETEXILATE"), product("2", "ASPIRIN")])

    assert report.findings == ()


async def test_a_solvent_named_in_a_label_is_not_a_mention() -> None:
    rasburicase = LabelSection(
        "rasburicase", "RASBURICASE: drug interactions", ("Use an ice water bath.",), "u"
    )
    check = CheckInteractions(FakeStore(WARFARIN_ASPIRIN), FakeLabels({"rasburicase": rasburicase}))

    report = await check.run([product("1", "RASBURICASE"), product("2", "WATER")])

    assert report.findings == ()


async def test_a_label_stored_under_the_registry_spelling_is_still_found() -> None:
    # labels are stored under the registry's own key ("torsemide"); the source's spelling
    # ("torasemide") is what the name resolves to
    torsemide = LabelSection(
        "torsemide", "TORSEMIDE: drug interactions", ("Dabigatran exposure may rise.",), "u"
    )
    check = CheckInteractions(FakeStore(WARFARIN_ASPIRIN), FakeLabels({"torsemide": torsemide}))

    report = await check.run([product("1", "TORSEMIDE"), product("2", "DABIGATRAN ETEXILATE")])

    assert [(f.kind, f.quote) for f in report.findings] == [
        ("label_mention", "Dabigatran exposure may rise.")
    ]


async def test_a_label_naming_the_same_substance_under_a_longer_name_is_not_a_mention() -> None:
    # sample reviewed 2026-12-06: the mycophenolate label names "mycophenolate mofetil", the
    # calcium chloride label names "calcium": the same medicine, not one acting with another
    mycophenolate = LabelSection(
        "mycophenolate",
        "MYCOPHENOLATE: drug interactions",
        ("Antacids reduce mycophenolate mofetil efficacy.",),
        "u",
    )
    check = CheckInteractions(
        FakeStore(WARFARIN_ASPIRIN), FakeLabels({"mycophenolate": mycophenolate})
    )

    report = await check.run([product("1", "MYCOPHENOLATE"), product("2", "MYCOPHENOLATE MOFETIL")])

    assert [f.kind for f in report.findings] == []


class FakeVerdicts:
    def __init__(self, *rejected: tuple[str, str, str]) -> None:
        self.no = set(rejected)

    async def rejected(
        self, mentions: Collection[tuple[str, str, str]]
    ) -> set[tuple[str, str, str]]:
        return self.no & set(mentions)


PONESIMOD_LABEL = LabelSection(
    "ponesimod",
    "PONESIMOD: drug interactions",
    (
        "PONVORY can generally be started immediately after discontinuation of beta interferon "
        "or glatiramer acetate.",
    ),
    "u",
)
SWITCH = PONESIMOD_LABEL.texts[0]


async def test_a_mention_the_model_judged_not_an_interaction_is_hidden() -> None:
    # sample reviewed 2026-12-06: switching from glatiramer is not taking the two together
    check = CheckInteractions(
        FakeStore(WARFARIN_ASPIRIN),
        FakeLabels({"ponesimod": PONESIMOD_LABEL}),
        FakeVerdicts(("ponesimod", "glatiramer", quote_id(SWITCH))),
    )

    report = await check.run([product("1", "PONESIMOD"), product("2", "GLATIRAMER ACETATE")])

    assert report.findings == ()


async def test_a_judgement_of_another_sentence_does_not_hide_the_mention() -> None:
    # the label changed since it was judged: the new sentence is shown until it is judged
    check = CheckInteractions(
        FakeStore(WARFARIN_ASPIRIN),
        FakeLabels({"ponesimod": PONESIMOD_LABEL}),
        FakeVerdicts(("ponesimod", "glatiramer", quote_id("An older sentence."))),
    )

    report = await check.run([product("1", "PONESIMOD"), product("2", "GLATIRAMER ACETATE")])

    assert [f.quote for f in report.findings] == [SWITCH]


async def test_when_one_labels_sentence_is_rejected_the_other_label_is_read() -> None:
    glatiramer = LabelSection(
        "glatiramer", "GLATIRAMER: drug interactions", ("Ponesimod adds to the effect.",), "g"
    )
    check = CheckInteractions(
        FakeStore(WARFARIN_ASPIRIN),
        FakeLabels({"ponesimod": PONESIMOD_LABEL, "glatiramer": glatiramer}),
        FakeVerdicts(("ponesimod", "glatiramer", quote_id(SWITCH))),
    )

    report = await check.run([product("1", "PONESIMOD"), product("2", "GLATIRAMER ACETATE")])

    assert [(f.quote, f.source_ref) for f in report.findings] == [
        ("Ponesimod adds to the effect.", "g")
    ]
