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
