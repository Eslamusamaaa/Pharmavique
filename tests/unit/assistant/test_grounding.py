"""The checking model's verdict decides which sentences go (owner, 2026-12-07); a reply that leaves
a sentence without a verdict gives no usable check. Names no source gives are removed by code."""

import pytest

from pharmavique.assistant.domain.grounding import (
    IncompleteVerdicts,
    Verdict,
    unsupported_sentences,
    without_unknown_names,
)

SOURCES = (
    '{"records":[{"cite":1,"trade_name_en":"XOFIGO 1100 kBq/ml Solution for Injection",'
    '"ingredients":["RADIUM RA-223 DICHLORIDE"],"legal_status":"Prescription"}]}',
    "Monitor for infusion reactions and withhold CAMPATH for Grade 3 or 4 reactions.",
)


def test_a_supported_sentence_is_kept_on_the_model_verdict_alone() -> None:
    # owner, 2026-12-07: the quote is not looked up again (eval run 2026-12-06: 11 of 13 wrong
    # answers were right ones whose quote the lookup missed)
    sentences = ["الاسم العلمي لدواء HYMPAVZI هو مارستاسيماب، برقم تسجيل 2509258264 [1]."]
    verdicts = {1: Verdict("supported", '"trade_name_en":"HYMPAVZI","ingredients":["X"]')}

    assert unsupported_sentences(sentences, verdicts) == []


def test_an_unsupported_sentence_is_listed() -> None:
    sentences = ["Common drops include Fakedrolol [1].", "Xofigo is given by injection [1]."]
    verdicts = {
        1: Verdict("unsupported", ""),
        2: Verdict("supported", "Solution for Injection"),
    }

    assert unsupported_sentences(sentences, verdicts) == [sentences[0]]


def test_a_sentence_with_no_claim_is_kept() -> None:
    sentences = ["اسأل الصيدلي قبل أي تغيير.", "الجرعة 5 ملجم [1]."]
    verdicts = {1: Verdict("none", ""), 2: Verdict("none", "")}

    assert unsupported_sentences(sentences, verdicts) == []


@pytest.mark.parametrize("kind", ["", "maybe"])
def test_a_verdict_the_check_does_not_know_removes_the_sentence(kind: str) -> None:
    sentences = ["Xofigo is given by injection [1]."]

    assert unsupported_sentences(sentences, {1: Verdict(kind, "")}) == sentences


def test_a_reply_that_skips_a_sentence_is_incomplete() -> None:
    with pytest.raises(IncompleteVerdicts):
        unsupported_sentences(["one.", "two."], {1: Verdict("none", "")})


def test_a_partly_supported_sentence_whose_clause_is_copied_with_its_comma_keeps_the_rest() -> None:
    # eval run 2026-12-06: the clause came with the comma before it and the whole sentence went
    sentence = (
        "هذا يعني أن الدراسات أظهرت خطراً أعلى للوفاة مع هذا الدواء، لذا يُستخدم بحذر شديد وفي "
        "حالات محددة فقط تحت إشراف طبي في المستشفيات."
    )
    remove = "، لذا يُستخدم بحذر شديد وفي حالات محددة فقط تحت إشراف طبي في المستشفيات."

    flagged = unsupported_sentences(
        [sentence], {1: Verdict("partly", "increase in mortality", remove=remove)}
    )

    assert flagged == [remove.strip()]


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

    assert unsupported_sentences([sentence], verdicts) == ["وهو يستخدم في علاج سرطان البروستاتا"]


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

    assert unsupported_sentences([sentence], verdicts) == [sentence]
