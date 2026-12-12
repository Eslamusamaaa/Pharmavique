"""Answers built on free text (web pages, documents), and answers about what a medicine is, whether
it suits someone or what it interacts with, are checked against what the tools returned: any
sentence that states something no source says is removed, whatever the medicine, the model or the
question. Other registry-only answers (a price, a company) are left to the number check."""

from collections.abc import Sequence

import pytest

from pharmavique.assistant.application.ask import AskAssistant
from pharmavique.assistant.application.ports import AgentRun
from pharmavique.assistant.domain.answers import Citation, Level
from pharmavique.assistant.domain.conversation import Turn
from pharmavique.assistant.domain.guardrails import (
    UNSUPPORTED_NOTE,
    UNSUPPORTED_REPLY,
    without_listed_sentences,
)

WEB = Citation("web:1", "page", "https://example.org/a", "web", None)
DOC = Citation("doc:1", "label", "https://example.org/b", "document", None)
REG = Citation("catalog:1", "drug", "https://example.org/c", "catalog", None)

SUPPORTED = "Condition X is treated with eye drops that lower pressure [1]."
INVENTED = "Common drops include Fakedrolol and Inventamide [1]."


class Runner:
    def __init__(self, text: str, citations: tuple[Citation, ...]) -> None:
        self._run = AgentRun(
            text, citations, ("web_search",), evidence=("eye drops lower pressure",)
        )

    async def run(
        self,
        question: str,
        level: Level,
        register_number: str | None,
        *,
        spoken: bool = False,
        history: Sequence[Turn] = (),
        guidance: str = "",
        review: object = None,
        progress: object = None,
    ) -> AgentRun:
        return self._run


class Checker:
    def __init__(self, flagged: list[str] | Exception) -> None:
        self.flagged = flagged
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def unsupported(self, answer: str, sources: Sequence[str]) -> list[str]:
        self.calls.append((answer, tuple(sources)))
        if isinstance(self.flagged, Exception):
            raise self.flagged
        return self.flagged


async def ask(text: str, citations: tuple[Citation, ...], checker: Checker) -> str:
    assistant = AskAssistant(Runner(text, citations), checker=checker, triage=False)
    return (await assistant.ask("q?", Level.PATIENT, None)).text


async def test_an_invented_sentence_in_a_web_answer_is_removed() -> None:
    checker = Checker([INVENTED])

    text = await ask(f"{SUPPORTED} {INVENTED}", (WEB,), checker)

    assert INVENTED not in text
    assert SUPPORTED in text
    assert UNSUPPORTED_NOTE in text
    assert checker.calls[0][1] == ("eye drops lower pressure",)


async def test_a_document_answer_is_checked_too() -> None:
    checker = Checker([])

    text = await ask(SUPPORTED, (DOC,), checker)

    assert text == SUPPORTED
    assert len(checker.calls) == 1


async def test_a_registry_only_answer_is_not_sent_to_the_checker() -> None:
    checker = Checker([SUPPORTED])

    text = await ask(SUPPORTED, (REG,), checker)

    assert text == SUPPORTED
    assert checker.calls == []


async def test_when_nothing_supported_is_left_the_answer_is_withheld() -> None:
    text = await ask(INVENTED, (WEB,), Checker([INVENTED]))

    assert text == UNSUPPORTED_REPLY


async def test_a_failing_checker_keeps_the_answer() -> None:
    text = await ask(SUPPORTED, (WEB,), Checker(RuntimeError("down")))

    assert text == SUPPORTED


def test_flagged_sentences_are_found_despite_spacing_and_list_marks() -> None:
    answer = (
        f"Intro sentence that is fine and long enough.\n- {INVENTED}\n- Another fine line here."
    )

    kept = without_listed_sentences(answer, [f"  {INVENTED.lower()} "])

    assert kept is not None
    assert "Fakedrolol" not in kept
    assert "Another fine line here." in kept


async def test_a_new_chat_drops_sentences_about_an_earlier_turn_a_follow_up_keeps_them() -> None:
    from pharmavique.assistant.domain.conversation import Turn

    text = f"{SUPPORTED} بخصوص سؤالك السابق، المنتج نفسه مسجل في السجل [1]."
    registry = (REG,)

    alone = await AskAssistant(Runner(text, registry), triage=False).ask("q?", Level.PATIENT, None)
    following = await AskAssistant(Runner(text, registry), triage=False).ask(
        "q?", Level.PATIENT, None, history=[Turn("user", "first q"), Turn("assistant", "first a")]
    )

    assert "سؤالك السابق" not in alone.text
    assert SUPPORTED in alone.text
    assert "سؤالك السابق" in following.text


def test_removing_the_last_sentence_of_a_list_line_keeps_the_next_line_apart() -> None:
    answer = (
        "Warnings from the label [1]:\n"
        "- Liver disease: ask a doctor first. It also cures colds.\n"
        "- Allergy: do not use it if you are allergic to it.\n"
        "Ask the pharmacist if you take other medicines."
    )

    kept = without_listed_sentences(answer, ["It also cures colds."])

    assert kept is not None
    assert "- Liver disease: ask a doctor first.\n- Allergy:" in kept
    assert "cures" not in kept


def test_a_heading_left_with_nothing_under_it_goes_too() -> None:
    answer = (
        "Ibuprofen is an anti-inflammatory medicine in the SFDA registry [1].\n\n"
        "**Uses on the US label:**\n"
        "- Invented use one.\n"
        "- Invented use two."
    )

    kept = without_listed_sentences(answer, ["Invented use one.", "Invented use two."])

    assert kept is not None
    assert "Uses on the US label" not in kept
    assert kept.startswith("Ibuprofen is an anti-inflammatory medicine")


def test_a_citation_whose_sentence_went_does_not_stay_on_a_line_of_its_own() -> None:
    answer = (
        "Side effects on the US label:\n"
        "It invents a side effect.\n"
        "[2]\n"
        "- Serious skin reactions: stop and seek medical help. [2]"
    )

    kept = without_listed_sentences(answer, ["It invents a side effect."])

    assert kept is not None
    assert "\n[2]\n" not in kept
    assert "- Serious skin reactions: stop and seek medical help. [2]" in kept


@pytest.mark.parametrize("question", ["هل ينفع آخذ اوقمنتين؟", "هل يتعارض كونكور مع الاسبرين؟"])
async def test_a_registry_only_answer_to_a_safety_or_interaction_question_is_checked(
    question: str,
) -> None:
    # QA 2026-12-02: "can I take Augmentin?" was answered from the registry rows alone, with an
    # interaction "not recorded" that was never looked up and other antibiotic families to use
    invented = "مصدر التفاعلات لا يسجل تفاعلاً بينهما، ويمكن استخدام الماكروليدات بدلاً منه."
    checker = Checker([invented])
    assistant = AskAssistant(Runner(f"{SUPPORTED} {invented}", (REG,)), checker=checker)

    text = (await assistant.ask(question, Level.PATIENT, None)).text

    assert len(checker.calls) == 1
    assert "الماكروليدات" not in text
    assert SUPPORTED in text


async def test_a_registry_only_answer_to_a_price_question_is_left_to_the_number_check() -> None:
    checker = Checker([SUPPORTED])
    assistant = AskAssistant(Runner(SUPPORTED, (REG,)), checker=checker)

    text = (await assistant.ask("كم سعر بانادول؟", Level.PATIENT, None)).text

    assert checker.calls == []
    assert SUPPORTED in text


async def test_a_source_never_consulted_is_not_reported_even_when_the_check_fails() -> None:
    invented = "DDInter records no interaction between the two medicines."

    text = await ask(f"{SUPPORTED} {invented}", (WEB,), Checker(RuntimeError("busy")))

    assert "DDInter" not in text
    assert SUPPORTED in text


async def test_a_name_no_source_gives_is_removed_even_when_the_model_check_fails() -> None:
    # root cause B (evaluation report 2026-12-03): a check that times out must not let an
    # invented medicine through; names need no model
    text = await ask(f"{SUPPORTED} {INVENTED}", (WEB,), Checker(TimeoutError()))

    assert INVENTED not in text
    assert SUPPORTED in text


async def test_a_name_the_question_gave_is_known() -> None:
    answer = f"{SUPPORTED} Brufenix is not in our sources [1]."
    assistant = AskAssistant(Runner(answer, (WEB,)), checker=Checker([]), triage=False)

    text = (await assistant.ask("what is Brufenix?", Level.PATIENT, None)).text

    assert "Brufenix" in text


def test_a_flagged_trailing_clause_is_cut_and_the_rest_of_its_sentence_stays() -> None:
    answer = (
        "الاسم العلمي لـ Xofigo هو راديوم-223 دايكلورايد، وهو يستخدم في علاج السرطان [1].\n"
        "اسأل الصيدلي عن أي تفاصيل أخرى تخص الدواء."
    )

    kept = without_listed_sentences(answer, ["وهو يستخدم في علاج السرطان"])

    assert kept is not None
    assert "الاسم العلمي لـ Xofigo هو راديوم-223 دايكلورايد [1]." in kept
    assert "السرطان" not in kept


def test_a_clause_flagged_with_the_comma_before_it_is_cut_and_the_rest_stays() -> None:
    # eval run 2026-12-06: the model copies the clause with its comma; the whole sentence went
    answer = (
        "الاسم العلمي لدواء Spikevax XBB هو أندوسوميران (Andusomeran)، وهو لقاح mRNA محدث ضد "
        "كوفيد-19 [1].\nاسأل الصيدلي عن أي تفاصيل أخرى تخص الدواء."  # noqa: RUF001
    )

    kept = without_listed_sentences(answer, ["، وهو لقاح mRNA محدث ضد كوفيد-19"])

    assert kept is not None
    assert "الاسم العلمي لدواء Spikevax XBB هو أندوسوميران (Andusomeran) [1]." in kept
    assert "كوفيد" not in kept


class CitedRunner(Runner):
    def __init__(self, cited: tuple[str, ...]) -> None:
        self._run = AgentRun(
            SUPPORTED,
            (DOC,),
            ("search_documents",),
            evidence=("eye drops lower pressure", "eight other registry rows"),
            cited_evidence=cited,
        )


async def test_the_claim_check_reads_only_the_sources_the_answer_cites() -> None:
    # assistant speed plan D5: smaller and faster than every record the tools returned
    checker = Checker([])
    assistant = AskAssistant(
        CitedRunner(("eye drops lower pressure",)), checker=checker, triage=False
    )

    await assistant.ask("q", Level.PATIENT, None)

    assert checker.calls == [(SUPPORTED, ("eye drops lower pressure",))]


async def test_without_cited_sources_the_claim_check_reads_everything() -> None:
    checker = Checker([])
    assistant = AskAssistant(CitedRunner(()), checker=checker, triage=False)

    await assistant.ask("q", Level.PATIENT, None)

    assert checker.calls[0][1] == ("eye drops lower pressure", "eight other registry rows")
