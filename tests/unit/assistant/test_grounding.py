"""A sentence is kept as supported only when the checking model copies the source text that says it,
and that text really is in the sources (evaluation report 2026-12-03, root cause B: a bare
"supported / unsupported" verdict changed from one run to the next and deleted right answers)."""

import pytest

from pharmavique.assistant.domain.grounding import (
    IncompleteVerdicts,
    Verdict,
    quote_found,
    unsupported_sentences,
    without_unknown_names,
)

SOURCES = (
    '{"records":[{"cite":1,"trade_name_en":"XOFIGO 1100 kBq/ml Solution for Injection",'
    '"ingredients":["RADIUM RA-223 DICHLORIDE"],"legal_status":"Prescription"}]}',
    "Monitor for infusion reactions and withhold CAMPATH for Grade 3 or 4 reactions.",
)


@pytest.mark.parametrize(
    "quote",
    [
        "RADIUM RA-223 DICHLORIDE",
        '"ingredients":["RADIUM RA-223 DICHLORIDE"]',  # copied with the JSON around it
        "radium ra-223  dichloride",
        "withhold CAMPATH for Grade 3 or 4",
    ],
)
def test_a_quote_is_found_whatever_its_case_spacing_or_json_marks(quote: str) -> None:
    assert quote_found(quote, SOURCES)


@pytest.mark.parametrize("quote", ["RADIUM RA-224 DICHLORIDE", "", "  ", "a", "Grade 5 reactions"])
def test_a_quote_that_is_not_in_the_sources_is_not_found(quote: str) -> None:
    assert not quote_found(quote, SOURCES)


# Tool outputs as the claim check sees them (eval run 2026-12-06): JSON text, so a line break of
# the document is the two characters backslash and n.
HYMPAVZI = (
    '{"records":[{"cite":1,"register_number":"2509258264","trade_name_ar":"هيمبافزي",'
    '"trade_name_en":"HYMPAVZI","ingredients":["Marstacimab"],'
    '"strengths":["Marstacimab 150 mg/ml"]}]}'
)
SIGNALS = (
    '{"title":"Safety Signal of Rosuvastatin and the Risk of Peripheral coldness","text":"'
    "“A signal is defined by the SFDA as reported information on a possible causal relationship"
    "\\nbetween an adverse event and a drug, the relationship being unknown or incompletely"
    "\\ndocumented previously. Usually m ore than a single report is required"
    '"},{"title":"Safety Signals Identified by the SFDA (April - June) 2026","text":"'
    "Rosuvastatin Chest Pain - Suffocation Feeling - Muscle Pain - Acid Reflux (Oesophageal) - "
    "Fatigability Generalized - Headache Pending SFDA is validating this potential risk "
    "Inclisiran Ldl/Hdl Ratio Increased Pending SFDA is validating this potential risk "
    "Inclisiran Memory Impairment Pending SFDA is validating this potential risk Rosuvastatin "
    'Hypertension - Headache - Dizziness - Loss Of Balance - Nausea Pending"}'
)


# the register number, the English name and the ingredient, without the Arabic name between them
HYMPAVZI_QUOTE = (
    '"register_number":"2509258264","trade_name_en":"HYMPAVZI","ingredients":["Marstacimab"]'
)


def test_a_quote_across_a_line_break_of_the_json_text_is_found() -> None:
    quote = (
        "A signal is defined by the SFDA as reported information on a possible causal "
        "relationship between an adverse event and a drug, the relationship being unknown or "
        "incompletely documented previously."
    )

    assert quote_found(quote, [SIGNALS])


def test_a_quote_that_leaves_out_a_field_between_the_ones_it_copies_is_found() -> None:
    # the model skipped the Arabic name between the register number and the English name
    quote = HYMPAVZI_QUOTE

    assert quote_found(quote, [HYMPAVZI])


def test_a_quote_that_joins_two_rows_of_one_source_is_found() -> None:
    quote = (
        "Rosuvastatin Chest Pain - Suffocation Feeling - Muscle Pain - Acid Reflux (Oesophageal) "
        "- Fatigability Generalized - Headache - Hypertension - Dizziness - Loss Of Balance "
        "- Nausea"
    )

    assert quote_found(quote, [SIGNALS])


@pytest.mark.parametrize(
    "quote",
    [
        "Marstacimab Rosuvastatin",  # each piece is real, but in two different sources
        "Rosuvastatin Memory Fatigability Nausea",  # single words picked across one source
        '"trade_name_en":"HYMPAVZI","ingredients":["Inclisiran"]',  # one word in no source
    ],
)
def test_pieces_that_are_not_copied_text_of_one_source_are_not_a_quote(quote: str) -> None:
    assert not quote_found(quote, [HYMPAVZI, SIGNALS])


MIDAZOLAM = (
    '{"records":[{"cite":1,"register_number":"1707257771","trade_name_ar":"مودزال",'
    '"trade_name_en":"MODZAL 5MG/5ML INJECTION","ingredients":["MIDAZOLAM"]},'
    '{"cite":2,"register_number":"2012211490","trade_name_ar":"Midathetic",'
    '"trade_name_en":"Midathetic","ingredients":["MIDAZOLAM"]},{"cite":3,'
    '"trade_name_ar":"ميدازولام كالسكس","trade_name_en":"Midazolam Kalceks",'
    '"ingredients":["MIDAZOLAM"]},{"cite":4,"trade_name_ar":"حكمة ميدازولام 5 ملجم-1 مل",'
    '"trade_name_en":"HIKMA MIDAZOLAM 5MG-1ML AMPOULES","ingredients":["MIDAZOLAM"]},'
    '{"cite":5,"register_number":"2806260010","trade_name_ar":"أوروكسيلام",'
    '"trade_name_en":"Oroxelam","ingredients":["MIDAZOLAM"]},{"cite":6,'
    '"register_number":"0510200184","trade_name_ar":"زيرتازين",'
    '"trade_name_en":"ZERTAZINE 5MG\\\\5ML SYRUP","ingredients":["CETIRIZINE HYDROCHLORIDE"]}]}'
)


@pytest.mark.parametrize(
    "quote",
    [
        # pieces the model itself marked apart, with "..." or a line break
        "MODZAL 5MG/5ML INJECTION... Midathetic... Midazolam Kalceks... "
        "HIKMA MIDAZOLAM 5MG-1ML AMPOULES... Oroxelam",
        "MODZAL 5MG/5ML INJECTION\nMidathetic\nOroxelam",
        # a name copied with the backslash it has on the SFDA list (5MG\5ML): one in the quote,
        # two in the JSON text of the source
        "ZERTAZINE 5MG\\5ML SYRUP",
    ],
)
def test_a_quote_in_marked_pieces_or_with_a_backslash_is_found(quote: str) -> None:
    assert quote_found(quote, [MIDAZOLAM])


def test_marked_pieces_must_all_be_in_one_source() -> None:
    assert not quote_found("Midathetic... Peripheral coldness", [MIDAZOLAM, SIGNALS])


def test_a_partly_supported_sentence_whose_clause_is_copied_with_its_comma_keeps_the_rest() -> None:
    # eval run 2026-12-06: the clause came with the comma before it and the whole sentence went
    sentence = (
        "هذا يعني أن الدراسات أظهرت خطراً أعلى للوفاة مع هذا الدواء، لذا يُستخدم بحذر شديد وفي "
        "حالات محددة فقط تحت إشراف طبي في المستشفيات."
    )
    remove = "، لذا يُستخدم بحذر شديد وفي حالات محددة فقط تحت إشراف طبي في المستشفيات."
    sources = ["All-cause mortality: an increase in mortality was seen with tigecycline"]

    flagged = unsupported_sentences(
        [sentence], {1: Verdict("partly", "increase in mortality", remove=remove)}, sources
    )

    assert flagged == [remove.strip()]


def test_the_ingredient_sentence_with_a_quote_that_skips_a_field_is_kept() -> None:
    sentences = [
        "الاسم العلمي (المادة الفعالة) لدواء **HYMPAVZI** هو **مارستاسيماب (Marstacimab)**، "
        "وهو دواء مسجل في هيئة الغذاء والدواء السعودية برقم تسجيل 2509258264 [1]."
    ]
    quote = HYMPAVZI_QUOTE

    assert unsupported_sentences(sentences, {1: Verdict("supported", quote)}, [HYMPAVZI]) == []


def test_a_supported_sentence_with_a_real_quote_is_kept() -> None:
    sentences = ["الاسم العلمي لـ Xofigo هو راديوم-223 دايكلورايد [1]."]
    verdicts = {1: Verdict("supported", "RADIUM RA-223 DICHLORIDE")}

    assert unsupported_sentences(sentences, verdicts, SOURCES) == []


def test_a_supported_verdict_whose_quote_is_not_in_the_sources_removes_the_sentence() -> None:
    sentences = ["يستخدم لعلاج سرطان البروستاتا [1]."]
    verdicts = {1: Verdict("supported", "used to treat prostate cancer")}

    assert unsupported_sentences(sentences, verdicts, SOURCES) == sentences


def test_an_unsupported_sentence_is_listed() -> None:
    sentences = ["Common drops include Fakedrolol [1].", "Xofigo is given by injection [1]."]
    verdicts = {
        1: Verdict("unsupported", ""),
        2: Verdict("supported", "Solution for Injection"),
    }

    assert unsupported_sentences(sentences, verdicts, SOURCES) == [sentences[0]]


def test_a_sentence_with_no_claim_is_kept_without_a_quote() -> None:
    sentences = ["اسأل الصيدلي أو الطبيب قبل أي تغيير."]

    assert unsupported_sentences(sentences, {1: Verdict("none", "")}, SOURCES) == []


def test_a_sentence_with_a_number_and_unit_always_needs_a_quote() -> None:
    # "no claim" cannot hide a strength or a price
    sentences = ["التركيز 500 ملجم."]

    assert unsupported_sentences(sentences, {1: Verdict("none", "")}, SOURCES) == sentences


def test_a_reply_that_skips_a_sentence_is_incomplete() -> None:
    with pytest.raises(IncompleteVerdicts):
        unsupported_sentences(["one.", "two."], {1: Verdict("none", "")}, SOURCES)


def test_an_english_name_no_source_gives_removes_its_sentence() -> None:
    answer = (
        "Xofigo contains radium and is given by injection in hospitals [1]. "
        "Similar drugs include Inventamide [1]."
    )

    kept = without_unknown_names(answer, SOURCES)

    assert kept is not None
    assert "Inventamide" not in kept
    assert "Xofigo contains radium" in kept


def test_english_words_from_the_sources_the_question_and_source_names_are_known() -> None:
    answer = (
        "حسب SFDA وDailyMed، XOFIGO يعطى في Hospital؟ لا، الحقن Injection فقط [1]. "
        "Grade 3 reactions تستدعي إيقاف CAMPATH."
    )

    assert without_unknown_names(answer, (*SOURCES, "Hospital")) == answer


def test_ordinary_english_words_are_not_taken_for_names() -> None:
    answer = "Xofigo contains radium and is usually given in hospitals [1]."

    assert without_unknown_names(answer, SOURCES) == answer


def test_in_an_arabic_sentence_every_english_word_is_a_name_or_a_term() -> None:
    answer = "الاسم العلمي لهذا الدواء المسجل في الهيئة هو radium [1]. ومن البدائل inventamide [1]."

    kept = without_unknown_names(answer, SOURCES)

    assert kept is not None
    assert "inventamide" not in kept
    assert "radium" in kept


def test_another_form_of_a_source_word_is_known() -> None:
    # live 2026-12-03: the source says "Premedicate", the answer glossed "(premedication)"
    answer = "يعطى المريض أدوية مسبقة (premedication) قبل كل جرعة لتقليل ردة الفعل [2]."

    assert without_unknown_names(answer, ("Premedicate patients with an antihistamine",)) == answer


def test_a_short_unknown_word_needs_an_exact_match() -> None:
    answer = "الدواء يحتوي على مادة Xofix مع مواد أخرى مسجلة في الهيئة [1]."

    assert without_unknown_names(answer, ("XOFIGO 1100 kBq/ml",)) is None


def test_a_partly_supported_sentence_loses_only_its_unsupported_clause() -> None:
    # live 2026-12-03: the scientific name and a use from memory in one sentence; the whole
    # sentence went, and the right answer with it
    sentence = (
        "الاسم العلمي لـ Xofigo هو راديوم-223 دايكلورايد، وهو يستخدم في علاج سرطان البروستاتا [1]."
    )
    verdicts = {
        1: Verdict(
            "partly", "RADIUM RA-223 DICHLORIDE", remove="وهو يستخدم في علاج سرطان البروستاتا"
        )
    }

    assert unsupported_sentences([sentence], verdicts, SOURCES) == [
        "وهو يستخدم في علاج سرطان البروستاتا"
    ]


@pytest.mark.parametrize(
    "remove",
    [
        "لـ Xofigo هو",  # not a clause: it starts mid-sentence
        "الاسم العلمي",  # the start of the sentence
        "something not in the sentence",
    ],
)
def test_a_part_that_is_not_a_trailing_clause_removes_the_whole_sentence(remove: str) -> None:
    sentence = "الاسم العلمي لـ Xofigo هو راديوم، وهو يستخدم في علاج السرطان [1]."
    verdicts = {1: Verdict("partly", "RADIUM RA-223 DICHLORIDE", remove=remove)}

    assert unsupported_sentences([sentence], verdicts, SOURCES) == [sentence]


def test_a_partly_supported_sentence_needs_a_real_quote_for_what_stays() -> None:
    sentence = "الاسم العلمي هو مادة أخرى، وهو يستخدم في علاج السرطان [1]."
    verdicts = {1: Verdict("partly", "OTHER SUBSTANCE", remove="وهو يستخدم في علاج السرطان")}

    assert unsupported_sentences([sentence], verdicts, SOURCES) == [sentence]
