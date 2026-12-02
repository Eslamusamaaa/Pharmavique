"""Reading the drug-interactions section out of an openFDA label answer."""

from typing import Any

from pharmavique.knowledge.infrastructure.openfda import parse_label


def label(**fields: Any) -> dict[str, Any]:
    base = {
        "set_id": "0cbce382-9c88-4f58-ae0f-532a841e8f95",
        "effective_time": "20240112",
        "openfda": {"generic_name": ["WARFARIN SODIUM"]},
    }
    return base | fields


def test_the_interactions_text_is_joined_with_its_source_page_and_date() -> None:
    payload = {
        "results": [label(drug_interactions=["7 DRUG INTERACTIONS Bleeding risk.", "7.1 General."])]
    }

    found = parse_label(payload)

    assert found is not None
    assert found.generic_name == "WARFARIN SODIUM"
    assert found.text == "7 DRUG INTERACTIONS Bleeding risk.\n\n7.1 General."
    assert found.effective_time == "2024-01-12"
    assert found.source_ref == (
        "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=0cbce382-9c88-4f58-ae0f-532a841e8f95"
    )


def test_the_first_label_that_has_an_interactions_section_is_used() -> None:
    payload = {"results": [label(), label(set_id="b", drug_interactions=["Second label text."])]}

    found = parse_label(payload)

    assert found is not None
    assert found.text == "Second label text."


def test_no_results_or_no_interactions_section_gives_nothing() -> None:
    assert parse_label({"results": []}) is None
    assert parse_label({"results": [label()]}) is None
    assert parse_label({"error": {"code": "NOT_FOUND"}}) is None


def test_a_single_ingredient_wanted_skips_combination_labels() -> None:
    combo = label(
        set_id="combo",
        drug_interactions=["Combination text."],
        openfda={"generic_name": ["HYDROCODONE BITARTRATE AND ACETAMINOPHEN"]},
    )
    single = label(
        set_id="single",
        drug_interactions=["Single text."],
        openfda={"generic_name": ["ACETAMINOPHEN"]},
    )

    found = parse_label({"results": [combo, single]}, wanted="acetaminophen")

    assert found is not None
    assert found.set_id == "single"
    assert parse_label({"results": [combo]}, wanted="acetaminophen") is None


def test_a_salt_form_of_the_wanted_name_is_accepted() -> None:
    payload = {"results": [label(drug_interactions=["Text."])]}

    found = parse_label(payload, wanted="warfarin")

    assert found is not None
    assert found.generic_name == "WARFARIN SODIUM"


def test_the_other_label_sections_of_the_same_label_come_along_by_name() -> None:
    payload = {
        "results": [
            label(
                drug_interactions=["Interactions text."],
                contraindications=["Contraindicated in pregnancy."],
                pregnancy=["Pregnancy text."],
                lactation=["Lactation text."],
                information_for_patients=["Take with food."],
                dosage_and_administration=["Never kept: dosing."],
            )
        ]
    }

    found = parse_label(payload)

    assert found is not None
    assert dict(found.sections) == {
        "contraindications": "Contraindicated in pregnancy.",
        "pregnancy": "Pregnancy text.",
        "lactation": "Lactation text.",
        "information_for_patients": "Take with food.",
    }


def test_side_effects_warnings_and_uses_are_kept_and_never_dosing() -> None:
    payload = {
        "results": [
            label(
                indications_and_usage=["Uses text."],
                adverse_reactions=["Adverse text."],
                warnings_and_cautions=["Warnings text."],
                boxed_warning=["Boxed text."],
                dosage_and_administration=["Never kept: dosing."],
                overdosage=["Never kept: amounts."],
            )
        ]
    }

    found = parse_label(payload)

    assert found is not None
    assert found.text == ""  # a label without an interactions section still counts
    assert dict(found.sections) == {
        "indications_and_usage": "Uses text.",
        "boxed_warning": "Boxed text.",
        "warnings_and_cautions": "Warnings text.",
        "adverse_reactions": "Adverse text.",
    }


def test_an_otc_label_brings_its_own_warning_sections() -> None:
    payload = {
        "results": [
            label(
                purpose=["Pain reliever."],
                warnings=["Liver warning."],
                do_not_use=["With other products containing the same ingredient."],
                stop_use=["If redness or swelling is present."],
                ask_doctor=["If you have liver disease."],
            )
        ]
    }

    found = parse_label(payload)

    assert found is not None
    assert set(dict(found.sections)) == {
        "purpose",
        "warnings",
        "do_not_use",
        "stop_use",
        "ask_doctor",
    }


def test_the_most_complete_label_of_the_wanted_drug_is_chosen() -> None:
    thin = label(set_id="thin", drug_interactions=["Interactions."])
    full = label(
        set_id="full",
        drug_interactions=["Interactions."],
        adverse_reactions=["Adverse."],
        warnings=["Warnings."],
    )

    found = parse_label({"results": [thin, full]}, wanted="warfarin")

    assert found is not None
    assert found.set_id == "full"


# Which label stands for an ingredient (2026-12: "olmesartan" took the label of an olmesartan and
# hydrochlorothiazide product, "zinc" that of zinc oxide, "calcium" that of calcium acetate, because
# only the first word was compared). Invented names: nothing here knows a real medicine.


def named(
    generic_name: str, set_id: str = "a", routes: list[str] | None = None, **fields: Any
) -> dict[str, Any]:
    openfda: dict[str, Any] = {"generic_name": [generic_name]}
    if routes is not None:
        openfda["route"] = routes
    return label(set_id=set_id, drug_interactions=["Interactions."], openfda=openfda, **fields)


def test_the_whole_name_must_be_the_ingredient_not_only_its_first_word() -> None:
    from pharmavique.knowledge.infrastructure.openfda import is_label_of

    assert is_label_of("ZORVASTATIN", "zorvastatin")
    assert is_label_of("ZORVASTATIN MEDOXOMIL", "zorvastatin")  # a salt or ester word
    assert is_label_of("ZORVASTATIN TABLETS 20 MG", "zorvastatin")  # a form or a strength
    assert is_label_of("ZORVASTATIN HYCLATE", "zorvastatin hyclate")
    assert is_label_of("ZORVASTATIN", "zorvastatin hyclate")
    # another word is another ingredient, however it is joined
    assert not is_label_of("ZORVASTATIN MEDOXOMIL-PLENAZIDE", "zorvastatin")
    assert not is_label_of("ZORVASTATIN HYDROCHLORIDE PLENOLOL MALEATE", "zorvastatin")
    assert not is_label_of("ZORVASTATIN 1% QUIMBA 0.5% MIRACLE BALM", "zorvastatin")
    assert not is_label_of("ZORVA - QUIMBA - PLENOL", "zorva")
    assert not is_label_of("ZORVASTATIN COMPLEX", "zorvastatin")


def test_a_salt_named_alone_keeps_its_partner_word() -> None:
    from pharmavique.knowledge.infrastructure.openfda import is_label_of

    assert is_label_of("SODIUM GLUCONATE", "sodium gluconate")
    assert not is_label_of("SODIUM FERRIC GLUCONATE COMPLEX IN SUCROSE", "sodium gluconate")
    assert is_label_of("ARGININE HYDROCHLORIDE", "arginine")
    assert is_label_of("SODIUM ACETATE", "acetate sodium")  # word order differs


def test_a_metal_alone_needs_the_same_name_not_any_of_its_salts() -> None:
    from pharmavique.knowledge.infrastructure.openfda import is_label_of

    # the registry key "zinc" stands for several zinc salts: none of them speaks for all
    assert not is_label_of("ZINC OXIDE", "zinc")
    assert not is_label_of("ZINC SULFATE", "zinc")
    assert not is_label_of("CALCIUM ACETATE", "calcium")
    assert is_label_of("ZINC", "zinc")


def test_the_us_suffix_of_a_biologic_and_an_l_prefix_are_the_same_ingredient() -> None:
    from pharmavique.knowledge.infrastructure.openfda import is_label_of

    assert is_label_of("ZORVAMAB-ABCD", "zorvamab")
    assert is_label_of("L-ZORVINE", "zorvine")
    assert is_label_of("ZORVINOGEN (HUMAN)", "human zorvinogen")


def test_a_combination_or_a_homeopathic_label_is_never_chosen() -> None:
    combo = named("ZORVASTATIN MEDOXOMIL-PLENAZIDE", "combo")
    homeopathic = named("ZORVASTATIN", "homeo", active_ingredient=["Zorvastatin 30C HPUS"])
    homeopathic_use = named("ZORVASTATIN", "homeo2", purpose=["Homeopathic remedy."])

    assert parse_label({"results": [combo, homeopathic, homeopathic_use]}, "zorvastatin") is None


async def test_more_results_are_read_when_the_first_page_holds_only_combinations() -> None:
    import httpx

    from pharmavique.knowledge.infrastructure.openfda import OpenFdaLabels

    combos = [named(f"ZORVASTATIN AND PLENOL {i}", f"c{i}") for i in range(25)]
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        skip = int(request.url.params.get("skip", "0"))
        asked.append(str(skip))
        page = combos if skip == 0 else [named("ZORVASTATIN", "single")]
        return httpx.Response(200, json={"results": page})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        found = await OpenFdaLabels(client, delay=0).interactions_for("zorvastatin")

    assert found is not None
    assert found.set_id == "single"
    assert asked == ["0", "25"]


async def test_a_french_ine_spelling_is_tried_as_the_us_in_spelling() -> None:
    import httpx

    from pharmavique.knowledge.infrastructure.openfda import OpenFdaLabels

    def answer(request: httpx.Request) -> httpx.Response:
        if "zorvacine" in request.url.params["search"]:
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})
        return httpx.Response(200, json={"results": [named("ZORVACIN HYDROCHLORIDE")]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        found = await OpenFdaLabels(client, delay=0).interactions_for("zorvacine")

    assert found is not None
    assert found.generic_name == "ZORVACIN HYDROCHLORIDE"


def test_a_homeopathic_dilution_or_package_text_marks_a_label_homeopathic() -> None:
    potency = named("L-ZORVINE", "dilution", active_ingredient=["ACTIVE INGREDIENT: L-Zorvine 6X."])
    package = named(
        "ZORVINE",
        "package",
        package_label_principal_display_panel=["ZORVINE 6X HOMOPATHIC 1 FL OZ"],
    )
    warning = named("ZORVINE 30", "warning", warnings=["This homeopathic product is not tested."])
    medicine = named("ZORVINE", "medicine", active_ingredient=["Zorvine 500 mg"])

    found = parse_label({"results": [potency, package, warning, medicine]}, "zorvine")

    assert found is not None
    assert found.set_id == "medicine"


def test_with_routes_only_a_label_for_that_use_is_chosen() -> None:
    injection = named(
        "ZORVAMYCIN",
        "injection",
        routes=["INTRAVENOUS"],
    )
    drops = named("ZORVAMYCIN", "drops", routes=["OPHTHALMIC"])
    unknown = named("ZORVAMYCIN", "unknown")

    found = parse_label({"results": [injection, unknown, drops]}, "zorvamycin", "eye")

    assert found is not None
    assert found.set_id == "drops"
    assert found.routes == ("OPHTHALMIC",)
    assert parse_label({"results": [injection]}, "zorvamycin", "eye") is None


async def test_the_search_asks_for_the_routes_of_the_group() -> None:
    import httpx

    from pharmavique.knowledge.infrastructure.openfda import OPENFDA_ROUTES, OpenFdaLabels

    searches: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        searches.append(request.url.params["search"])
        drops = named("ZORVAMYCIN", "drops", routes=["OPHTHALMIC"])
        return httpx.Response(200, json={"results": [drops]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        found = await OpenFdaLabels(client, delay=0).interactions_for("zorvamycin", "eye")

    assert found is not None
    assert len(searches) == 1
    assert searches[0].startswith("openfda.generic_name:(zorvamycin) AND (")
    assert 'openfda.route:"OPHTHALMIC"' in searches[0]
    assert 'openfda.route:"INTRAVENOUS"' not in searches[0]
    assert set(OPENFDA_ROUTES) >= {"oral", "eye", "injection", "skin", "inhalation", "nose"}


# Some labels, biologics most of all, carry no openFDA route: their own text then has to name the
# use, and only one use.


def test_a_label_without_routes_counts_when_its_text_names_only_that_use() -> None:
    shot = named(
        "ZORVAMYCIN",
        "shot",
        description=["ZORVEX (zorvamycin) for injectable suspension, for intramuscular use."],
    )
    pills = named("ZORVAMYCIN", "pills", description=["ZORVEX tablets contain zorvamycin."])
    both = named("ZORVAMYCIN", "both", description=["Zorvamycin tablets and zorvamycin injection."])

    found = parse_label({"results": [pills, both, shot]}, "zorvamycin", "injection")

    assert found is not None
    assert found.set_id == "shot"
    assert parse_label({"results": [pills, both]}, "zorvamycin", "injection") is None


async def test_without_a_label_for_the_routes_labels_without_routes_are_read() -> None:
    import httpx

    from pharmavique.knowledge.infrastructure.openfda import OPENFDA_ROUTES, OpenFdaLabels

    searches: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        search = request.url.params["search"]
        searches.append(search)
        if "openfda.route" in search:
            return httpx.Response(404, json={"error": {"code": "NOT_FOUND"}})
        shot = named(
            "ZORVAMYCIN", "shot", description=["Zorvamycin injection, for intravenous use."]
        )
        return httpx.Response(200, json={"results": [shot]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        found = await OpenFdaLabels(client, delay=0).interactions_for("zorvamycin", "injection")

    assert found is not None
    assert found.set_id == "shot"
    assert len(searches) == 2
    assert "INTRAVITREAL" in OPENFDA_ROUTES["injection"]  # an injection into the eye
