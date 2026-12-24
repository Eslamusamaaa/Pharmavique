"""Normalization makes Arabic and Latin names comparable; one function for index and query."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pharmavique.shared_kernel.text import arabic_skeleton, normalize_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("بَانَادُول", "بانادول"),  # diacritics (spike 001: similarity was 0.118 without this)
        ("بانادول", "بانادول"),
        ("أموكسيسيلين", "اموكسيسيلين"),  # alef with hamza above
        ("إموكسيسيلين", "اموكسيسيلين"),  # alef with hamza below
        ("آموكسيسيلين", "اموكسيسيلين"),  # alef with madda
        ("اموكسيسيلين", "اموكسيسيلين"),
        ("بنادولى", "بنادولي"),  # alef maqsura to ya
        ("أسبرينة", "اسبرينه"),  # ta marbuta to ha
        ("بـــانادول", "بانادول"),  # tatweel
        ("مؤتمر", "موتمر"),  # waw with hamza
        ("شائع", "شايع"),  # ya with hamza
    ],
)
def test_arabic_variants_collapse_to_one_form(raw: str, expected: str) -> None:
    assert normalize_text(raw) == expected


def test_arabic_indic_and_persian_digits_become_ascii() -> None:
    assert normalize_text("بانادول ٥٠٠ مجم") == "بانادول 500 مجم"
    assert normalize_text("۵۰۰") == "500"


def test_latin_is_lowercased_and_accents_are_dropped() -> None:
    assert normalize_text("PANADOL Extra") == "panadol extra"
    assert normalize_text("Café") == "cafe"


def test_punctuation_becomes_spaces_but_decimals_survive() -> None:
    assert (
        normalize_text("Amoxicillin/Clavulanic-acid (500mg)")
        == "amoxicillin clavulanic acid 500 mg"
    )
    assert normalize_text("Vit. D3 0.5 mg") == "vit d 3 0.5 mg"
    assert normalize_text("٠٫٥ مجم") == "0.5 مجم"  # Arabic decimal separator


def test_arabic_punctuation_is_removed() -> None:
    assert normalize_text("بانادول، اكسترا؛ ٥٠٠") == "بانادول اكسترا 500"


@pytest.mark.parametrize("sign", ["\u2122", "\u2120", "\u00ae", "\u00a9", "\u24c7", "\u24e1"])
def test_a_trademark_sign_is_no_letter_of_the_name(sign: str) -> None:
    # "Acretin" with the sign after it became "acretintm", another word (a real box, 2026-12-24)
    assert normalize_text(f"Acretin{sign} 0.025%") == "acretin 0.025"
    assert normalize_text(f"بنترو{sign}") == "بنترو"


def test_letters_and_digits_are_separated_which_helps_with_ocr_text() -> None:
    assert normalize_text("paracetamol500mg") == "paracetamol 500 mg"


def test_whitespace_is_collapsed_and_edges_trimmed() -> None:
    assert normalize_text("  a \t b\n\nc  ") == "a b c"


def test_empty_and_blank_text_give_the_empty_string() -> None:
    assert normalize_text("") == ""
    assert normalize_text("  ، / ") == ""


def test_vowel_marks_case_and_extra_spaces_are_dropped() -> None:
    assert normalize_text("بَنادول اكسترا") == "بنادول اكسترا"
    assert normalize_text("PANADOL  Extra") == "panadol extra"


def test_arabic_and_latin_in_one_string_are_both_kept() -> None:
    assert normalize_text("Panadol بانادول") == "panadol بانادول"


@given(st.text(max_size=60))
def test_normalizing_twice_changes_nothing(text: str) -> None:
    once = normalize_text(text)
    assert normalize_text(once) == once


@given(st.text(max_size=60))
def test_output_has_no_leading_trailing_or_double_spaces(text: str) -> None:
    out = normalize_text(text)
    assert out == out.strip()
    assert "  " not in out


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("بانادول", "بندل"),  # the registry's spelling
        ("بنادول", "بندل"),  # how people write it: no alef after the first ba
        ("بندول", "بندل"),
        ("اموكسيسيلين", "امكسلن"),
        ("اموكسيسيللين", "امكسلن"),  # doubled lam
        ("panadol", "panadol"),  # Latin words are left alone
        ("500", "500"),
    ],
)
def test_the_arabic_skeleton_ignores_long_vowel_spelling(word: str, expected: str) -> None:
    assert arabic_skeleton(word) == expected


def test_a_word_of_only_vowel_letters_keeps_its_letters() -> None:
    # nothing is left to compare if every letter were dropped, so the word stays as it is
    assert arabic_skeleton("او") == "او"


def test_arabic_word_forms_drop_a_joined_article_or_preposition() -> None:
    from pharmavique.shared_kernel.text import arabic_word_forms

    assert arabic_word_forms("البروفين") == ("البروفين", "بروفين")
    assert arabic_word_forms("للبروفين") == ("للبروفين", "بروفين")
    assert arabic_word_forms("وبالبروفين") == ("وبالبروفين", "بروفين")
    # a word that only starts with those letters keeps its own form first, and a short rest is
    # never offered (ل + ابن is not a name)
    assert arabic_word_forms("لابن") == ("لابن",)
    assert arabic_word_forms("panadol") == ("panadol",)
    assert arabic_word_forms("بنادول") == ("بنادول",)  # a first ب is part of most names
