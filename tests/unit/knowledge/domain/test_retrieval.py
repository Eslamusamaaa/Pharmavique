"""What the assistant reads of the retrieved passages: neighbours joined, the part that answers.

Evaluation 2026-12-06: the model gets 4 passages of 800 characters (a larger call is refused by the
free model plan), but the passages are 1,200 characters and were cut from the start, so 29 of 150
answers were never shown to it; and the 4 places often went to neighbouring pieces of one section.
"""

from pharmavique.knowledge.domain.retrieval import Passage, distinct, excerpt, gather


def piece(chunk_id: str, row_key: str, position: int, text: str) -> Passage:
    return Passage(
        chunk_id=chunk_id,
        list_name="us-labels",
        title=f"{row_key}: side effects",
        text=text,
        source_ref="https://dailymed.nlm.nih.gov/x",
        published=None,
        register_numbers=(),
        ocr=False,
        row_key=row_key,
        position=position,
    )


def test_neighbouring_pieces_of_one_section_take_one_place_with_their_text_joined() -> None:
    ranked = [
        piece("a1", "a", 1, "Nausea and fatigue were common. The most common"),
        piece("b0", "b", 0, "Other drug."),
        piece("a2", "a", 2, "The most common laboratory abnormalities were increased AST."),
        piece("a5", "a", 5, "Far away in the section."),
    ]

    found = gather(ranked, limit=3)

    assert [p.chunk_id for p in found] == ["a1", "b0", "a5"]
    assert found[0].text == (
        "Nausea and fatigue were common. The most common laboratory abnormalities were "
        "increased AST."
    )


def test_joined_pieces_keep_the_order_of_the_document_and_drop_their_overlap() -> None:
    ranked = [piece("a2", "a", 2, "two three four"), piece("a1", "a", 1, "one two three")]

    (found,) = gather(ranked, limit=4)

    assert found.text == "one two three four"


def test_a_short_text_is_given_whole() -> None:
    assert excerpt("Short text.", "anything", 800) == "Short text."


def test_the_excerpt_is_the_part_holding_most_of_the_query_words() -> None:
    filler = "Patients were followed for many months in this trial. " * 20
    answer = "Remove the NEUPRO patch before magnetic resonance imaging or cardioversion."
    text = filler + answer + " " + filler

    found = excerpt(text, "NEUPRO patch MRI magnetic resonance cardioversion", 300)

    assert answer in found
    assert len(found) <= 300
    assert found in text  # the words are the document's own, never rewritten


def test_without_any_query_word_in_it_the_excerpt_is_the_start() -> None:
    text = "First sentence here. " * 60

    # it ends at the last sentence end in the window, not in the middle of a sentence (RAG 12)
    assert excerpt(text, "unrelated words", 100) == ("First sentence here. " * 4).strip()


def test_a_window_without_a_late_sentence_end_ends_at_a_whole_word() -> None:
    text = "Short. " + "word " * 100

    assert excerpt(text, "unrelated", 60) == text[:60].rsplit(" ", 1)[0]


def test_passages_with_the_same_text_take_one_place() -> None:
    first = Passage("a", "dhpc", "T", "Same  text.", "u", None, (), False)
    copy = Passage("b", "rmm", "T", "same text.", "u", None, (), False)
    other = Passage("c", "dhpc", "T", "Other.", "u", None, (), False)

    assert distinct([first, copy, other]) == [first, other]
