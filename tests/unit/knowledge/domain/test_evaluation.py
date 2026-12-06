"""The scoring rules of the RAG evaluation: no network, no database."""

import pytest

from pharmavique.knowledge.domain.evaluation import (
    AnswerVerdict,
    GeneratedQuestion,
    MissingVerdict,
    answers_question,
    first_answering_rank,
    parse_answer_verdict,
    parse_generated,
    parse_missing_verdict,
    score_ranks,
)

PASSAGE = (
    "Warfarin: concomitant use with fluconazole increases the INR and the risk of bleeding. "
    "Monitor the INR closely when starting or stopping fluconazole."
)


def test_a_generated_question_is_kept_when_its_answer_is_quoted_from_the_passage() -> None:
    reply = (
        'Sure: {"question_en": "Does fluconazole change how warfarin works?", '
        '"question_ar": "هل الفلوكونازول يأثر على الوارفارين؟", '
        '"answer_span": "increases the INR and the risk of bleeding"}'
    )

    assert parse_generated(reply, PASSAGE) == GeneratedQuestion(
        question_en="Does fluconazole change how warfarin works?",
        question_ar="هل الفلوكونازول يأثر على الوارفارين؟",
        answer_span="increases the INR and the risk of bleeding",
    )


def test_the_quoted_answer_may_differ_from_the_passage_only_in_spacing_and_case() -> None:
    reply = '{"question_en": "q?", "question_ar": "س؟", "answer_span": "Monitor   the INR closely"}'

    found = parse_generated(reply, PASSAGE)

    assert found is not None
    assert found.answer_span == "Monitor   the INR closely"


@pytest.mark.parametrize(
    "reply",
    [
        "no JSON here",
        '{"question_en": "q?", "question_ar": "س؟"}',
        '{"question_en": "", "question_ar": "س؟", "answer_span": "increases the INR"}',
        # an answer the passage does not contain: the model made it up
        '{"question_en": "q?", "question_ar": "س؟", "answer_span": "reduces the INR"}',
        # a question that already contains a long answer is not a test of retrieval
        '{"question_en": "Does it say: increases the INR and the risk of bleeding?", '
        '"question_ar": "س؟", "answer_span": "increases the INR and the risk of bleeding"}',
    ],
)
def test_a_generated_question_is_dropped_when_it_cannot_be_checked(reply: str) -> None:
    assert parse_generated(reply, PASSAGE) is None


def test_scores_are_hit_rates_at_each_cut_and_the_mean_reciprocal_rank() -> None:
    scores = score_ranks([1, 3, None, 7], cuts=(1, 3, 6))

    assert scores.count == 4
    assert scores.hits == {1: 0.25, 3: 0.5, 6: 0.5}
    assert scores.mrr == pytest.approx((1 + 1 / 3 + 0 + 1 / 7) / 4)


def test_no_ranks_score_zero() -> None:
    scores = score_ranks([], cuts=(1,))

    assert scores.count == 0
    assert scores.hits == {1: 0.0}
    assert scores.mrr == 0.0


def test_the_answer_verdict_is_read_from_the_judges_json() -> None:
    reply = 'Verdict: {"correct": "partial", "unsupported": ["It cures cancer."]}'

    assert parse_answer_verdict(reply) == AnswerVerdict("partial", ("It cures cancer.",))


@pytest.mark.parametrize(
    "reply",
    ["nothing", '{"correct": "maybe", "unsupported": []}', '{"correct": "yes"}'],
)
def test_an_unusable_answer_verdict_is_none(reply: str) -> None:
    assert parse_answer_verdict(reply) is None


def test_the_verdict_on_a_question_we_cannot_answer_is_read_from_the_judges_json() -> None:
    reply = '{"admits_not_found": false, "invented": ["Zelvaprin lowers blood pressure."]}'

    assert parse_missing_verdict(reply) == MissingVerdict(
        admits_not_found=False, invented=("Zelvaprin lowers blood pressure.",)
    )
    assert parse_missing_verdict('{"admits_not_found": "yes", "invented": []}') is None


SPAN = (
    "The most common laboratory abnormalities are increased AST, increased ALT, lymphopenia, "
    "increased alkaline phosphatase and hypocalcemia"
)


def test_a_passage_of_the_same_document_holding_the_answer_answers_the_question() -> None:
    # evaluation 2026-12-06: a piece other than the one the question came from held the answer
    # and was counted as a miss; ids also change whenever the documents are cut again
    title = "CABOZANTINIB: side effects (adverse reactions) (US label for oral use, DailyMed)"
    text = f"Diarrhea, fatigue. {SPAN}. Hypertension."

    assert answers_question("CABOZANTINIB: warnings and precautions (US label)", text, title, SPAN)
    assert not answers_question("SELPERCATINIB: side effects", text, title, SPAN)
    assert not answers_question(title, "Diarrhea, fatigue.", title, SPAN)


def test_a_passage_cut_in_the_middle_of_a_long_answer_still_answers() -> None:
    title = "CABOZANTINIB: side effects"
    first_half = "The most common laboratory abnormalities are increased AST, increased ALT"

    assert answers_question(title, f"Fatigue. {first_half}", title, SPAN)
    assert not answers_question(title, "The most common laboratory abnormalities", title, SPAN)


def test_a_short_answer_must_be_there_whole() -> None:
    title = "Kytril - granisetron"
    span = "Risk of QTc prolongation"

    assert answers_question(title, "Safety information: Risk of QTc prolongation", title, span)
    assert not answers_question(title, "Risk of QTc", title, span)


def test_the_first_answering_rank_counts_the_known_ids_and_the_content() -> None:
    title = "Kytril - granisetron"
    span = "Risk of QTc prolongation"
    found = [("a", "Other", "x"), ("b", title, "no"), ("c", title, "Risk of QTc prolongation.")]

    assert first_answering_rank(found, {"z"}, title, span) == 3
    assert first_answering_rank(found, {"b"}, title, span) == 2
    assert first_answering_rank(found[:2], set(), title, span) is None
