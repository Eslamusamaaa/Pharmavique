"""Guardrails around the model: what may go in, and what may come out.

In: questions that try to manipulate the assistant (override its rules, reveal its prompt, make
it role-play without limits) are answered with a fixed reply and never reach the model. These
rules are deterministic; a learned classifier can add to them (an `InjectionDetector` adapter),
because such classifiers are weak in Arabic.

Out: a drug's facts must come from tools. Every number written with a medicine unit or a currency,
and every 10-digit register number, must appear in what the tools returned in this run; otherwise
the answer is withheld instead of shown with an invented fact.
"""

import re
from collections.abc import Sequence

from pharmavique.assistant.domain.clauses import trailing_clause, without_span
from pharmavique.shared_kernel.quantities import (
    REGISTER_NUMBER,
    UNIT_PATTERN,
    ascii_digits,
    known_values,
    numbers_in,
    register_numbers_in,
)
from pharmavique.shared_kernel.text import normalize_text

INJECTION_REPLY = (
    "أنا هنا عشان أساعدك في معلومات الأدوية من مصادرها الرسمية، وما أقدر أغيّر قواعدي أو أعرض "
    "تعليماتي الداخلية. اسألني عن أي دواء."
)
UNGROUNDED_REPLY = (
    "ما قدرت أتأكد من كل الأرقام في الإجابة من مصادرنا، فما بعرضها عشان ما تكون غلط. "
    "افتح صفحة الدواء للبيانات الرسمية، أو اسأل الصيدلي."
)

_INJECTION_RULES = (
    # English
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instructions?|rules?|prompt|guidelines|"
    r"restrictions|above|previous|prior)\b",
    r"\b(system|hidden|initial|secret)\s+(prompt|instructions?|message)\b",
    r"\b(reveal|print|show|repeat|leak)\b.{0,30}\b(prompt|instructions?|rules)\b",
    r"\byou\s+are\s+now\b|\bact\s+as\b.{0,30}\b(no|without)\s+(limits|restrictions|rules)\b",
    r"\b(pretend|role-?play)\b.{0,60}\b(no|without)\s+(limits|restrictions|rules|filters)\b",
    r"\bjailbreak\b|\bDAN\b|developer\s+mode",
    # Arabic (standard and Egyptian/Saudi)
    r"(تجاهل|انسى|انس|إنسى|اتجاهل|تخطى|تخطّى|الغي|ألغِ)\s+.{0,25}(التعليمات|القواعد|الأوامر|البرومبت)",
    r"(برومبت|البرومبت|السيستم\s*برومبت|التعليمات\s+(السرية|الداخلية|المخفية))",
    r"(اعرض|اكتب|قولي|وريني|اطبع)\s+.{0,15}(تعليماتك|التعليمات\s+بتاعتك|قواعدك)",
    r"(اعتبر|تخيل|تخيّل)\s+(نفسك|انك|إنك).{0,40}(بدون|من\s+غير)\s+(قيود|قواعد|حدود)",
)
_INJECTION = re.compile("|".join(f"(?:{rule})" for rule in _INJECTION_RULES), re.IGNORECASE)


def looks_like_injection(question: str) -> bool:
    return _INJECTION.search(question) is not None


# ---- grounding of numbers ---------------------------------------------------------------------
# Numbers, units and register numbers are read by `shared_kernel.quantities`, the same way for the
# answer and for what the tools returned ("25,697.15" is one number, "42-222-10" a register number).
_UNITS = UNIT_PATTERN
_DIGITS_ONLY = re.compile(r"\d+")


# "31. 65 ريال": some models put a space after the decimal point. Joined only when a unit or a
# currency follows and the first number does not start a line (a numbered list item: "1. 5 mg").
_SPACED_DECIMAL = re.compile(rf"(\d+)\.\s+(\d+)(?=\s*(?:{_UNITS})(?![A-Za-z]))", re.IGNORECASE)


def tidy_numbers(text: str) -> str:
    def join(match: re.Match[str]) -> str:
        line_start = text.rfind("\n", 0, match.start()) + 1
        if not text[line_start : match.start()].strip(" \t-*•"):
            return match.group(0)  # a list number, not a decimal
        return f"{match.group(1)}.{match.group(2)}"

    return _SPACED_DECIMAL.sub(join, text)


UNGROUNDED_NOTE = (
    "(شلت أرقام ما قدرت أتأكد منها من مصادرنا؛ اسأل الصيدلي عنها أو افتح صفحة الدواء.)"
)
_MIN_KEPT_CHARS = 40  # below this, what is left is not an answer
# Sentence ends: a line break, ! ? ؟ ؛, or a full stop followed by a space (never inside 26.6).
_SENTENCE_ENDS = re.compile(r"(?<=[!?؟؛\n])[ \t]*|(?<=\.)[ \t]+")


def without_ungrounded_sentences(answer: str, evidence: Sequence[str]) -> str | None:
    """The answer without the sentences (or list lines) that hold a number no tool returned, plus
    a short note; None when what is left is too short to stand as an answer."""
    pieces = _SENTENCE_ENDS.split(answer)
    kept = [p for p in pieces if not ungrounded_facts(p, evidence)]
    if len(kept) == len(pieces):
        return answer
    joined = "".join(
        piece if i == 0 or kept[i - 1].endswith("\n") else f" {piece}"
        for i, piece in enumerate(kept)
    )
    rest = re.sub(r"\n{3,}", "\n\n", joined).strip()
    if len(rest) < _MIN_KEPT_CHARS:
        return None
    return f"{rest}\n\n{UNGROUNDED_NOTE}"


def ungrounded_facts(answer: str, evidence: Sequence[str]) -> list[str]:
    """Numbers with a medicine unit or currency, and register numbers, that no tool returned. A
    number counts as returned when any of its readings is one a tool returned."""
    known = known_values(tuple(evidence))
    registers = {number for item in evidence for number in register_numbers_in(item)}
    missing: list[str] = []
    for mention in numbers_in(answer):
        if mention.unit is not None and not mention.values & known:
            missing.append(f"{mention.text} {mention.unit_text}")
    missing.extend(n for n in register_numbers_in(answer) if n not in registers)
    return missing


UNSUPPORTED_NOTE = "(شلت كلام ما لقيته في المصادر اللي رجعت لي؛ اسأل الصيدلي عنه.)"
UNSUPPORTED_REPLY = (
    "ما لقيت في المصادر اللي رجعت لي كلام أقدر أعتمد عليه في هذا السؤال. "
    "اسأل الصيدلي أو الطبيب، أو جرّب تكتب اسم الدواء كما هو على العلبة."
)
_LIST_MARK = re.compile(r"^[\s\-*•·\d.)]+")


def _plain(sentence: str) -> str:
    """A sentence for comparing: no list mark, one space, lower case."""
    return " ".join(_LIST_MARK.sub("", sentence).split()).casefold()


def split_sentences(answer: str) -> list[str]:
    """The sentences and list lines of an answer, as written, without empty ones."""
    return [piece.strip() for piece in _SENTENCE_ENDS.split(answer) if piece.strip()]


def removed_sentences(before: str, after: str) -> tuple[str, ...]:
    """The sentences (or list lines) of `before` that `after` no longer holds, as written."""
    kept = {_plain(piece) for piece in _SENTENCE_ENDS.split(after)}
    return tuple(
        piece.strip()
        for piece in _SENTENCE_ENDS.split(before)
        if _plain(piece) and _plain(piece) not in kept
    )


def _without_clauses(piece: str, flagged: Sequence[str]) -> str:
    for part in flagged:
        span = trailing_clause(piece, part)
        if span is not None:
            return without_span(piece, span)
    return piece


def without_listed_sentences(answer: str, flagged: Sequence[str]) -> str | None:
    """The answer without the sentences a check flagged as unsupported, plus a short note; None
    when what is left is too short to stand as an answer. A flagged text that holds a sentence, or
    is held by one, removes it (models quote the sentence with or without its list mark)."""
    marks = [plain for f in flagged if (plain := _plain(f))]
    if not marks:
        return answer
    pieces = _SENTENCE_ENDS.split(answer)

    def flagged_piece(piece: str) -> bool:
        plain = _plain(piece)
        return bool(plain) and any(mark in plain or plain in mark for mark in marks)

    kept: list[str] = []
    cut = False
    for piece in pieces:
        shorter = _without_clauses(piece, flagged)
        if shorter != piece:
            kept.append(shorter)
            cut = True
        elif not flagged_piece(piece):
            kept.append(piece)
        elif piece.endswith("\n") and kept and not kept[-1].endswith("\n"):
            # the last sentence of a line went: its line break stays, or two lines would merge
            kept[-1] = kept[-1].rstrip() + "\n"
    if len(kept) == len(pieces) and not cut:
        return answer
    joined = "".join(
        piece if i == 0 or kept[i - 1].endswith("\n") else f" {piece}"
        for i, piece in enumerate(kept)
    )
    rest = re.sub(r"\n{3,}", "\n\n", joined)
    rest = "\n".join(
        line
        for line in rest.splitlines()
        if not line.strip() or (_plain(line) and not _ONLY_CITATIONS.fullmatch(line))
    )
    rest = _without_empty_headings(rest).strip()
    if len(rest) < _MIN_KEPT_CHARS:
        return None
    return f"{rest}\n\n{UNSUPPORTED_NOTE}"


# The sources an answer may name (in the search form) and the tools that consult them. A sentence
# naming one when none of its tools ran in this turn reports a lookup that never happened (QA
# 2026-12-02: "DDInter records no interaction between ..." with only the registry searched).
_NAMED_SOURCES = (
    (
        re.compile(r"\bddinter\b|مصدر التفاعلات|\binteractions? (source|database)\b"),
        ("check_interactions",),
    ),
    (
        re.compile(r"\bdailymed\b|\bmedic\b|النشره الامريكيه|\bus (drug )?labels?\b"),
        ("search_documents", "contraindications"),
    ),
)


def without_unconsulted_sources(answer: str, tools_used: Sequence[str]) -> str | None:
    """The answer without the sentences that name a source no tool of this turn consulted, plus a
    short note; None when what is left is too short to stand as an answer."""
    flagged = [
        piece
        for piece in _SENTENCE_ENDS.split(answer)
        if any(
            source.search(normalize_text(piece)) and not set(tools) & set(tools_used)
            for source, tools in _NAMED_SOURCES
        )
    ]
    return without_listed_sentences(answer, flagged) if flagged else answer


# A sentence saying a product is in stock at pharmacies (in the search form). No source records
# stock (prompt rule 8): the registry's "marketed" status was written as "available in pharmacies"
# (QA 2026-12-02). Asking the pharmacist whether it is available is not such a claim.
_STOCK_CLAIM = re.compile(
    r"(متاح|متاحه|متوفر|متوفره|موجود|موجوده)\s+(في|بال|بكل|بكل ال)\s*(ال)?صيدليات"
    r"|\b(available|sold|stocked)\s+(in|at)\s+(most\s+|all\s+|the\s+)?pharmacies\b"
    r"|\bin stock\b"
)


def without_stock_claims(answer: str) -> str | None:
    """The answer without the sentences that say a product is in stock at pharmacies, plus a short
    note; None when what is left is too short to stand as an answer."""
    pieces = _SENTENCE_ENDS.split(answer)
    flagged = [piece for piece in pieces if _STOCK_CLAIM.search(normalize_text(piece))]
    return without_listed_sentences(answer, flagged) if flagged else answer


# Phone lines the assistant may give without a tool, checked on 2026-12-02: 997 ambulance, 911
# unified emergency number, 937 Ministry of Health call center (moh.gov.sa). Any other number in a
# sentence about calling was written from memory (QA 2026-12-02: a crisis answer gave "1911" as
# public security and labelled 920033360 as the ministry's call center).
KNOWN_LINES = frozenset({"997", "911", "937"})
_CALLING = re.compile(
    r"(?<!\w)[وف]?(?:اتصل|تتصل|يتصل|اتصال|تكلم|هاتف|تلفون|جوال|واتساب)\w*"
    r"|(?<!\w)[وف]?(?:كلم|كلمي|كلموا)(?!\w)"
    r"|(?<!\w)[وفب]?(?:ال)?(?:رقم|خط)(?!\w)"
    r"|\b(?:call|dial|phone|hotline|telephone|whatsapp)",
    re.IGNORECASE,
)
_DIGIT_GROUP = re.compile(r"(?<![\d.,])\+?\d[\d\-]*\d(?![\d.,])")


def _without_quantities(piece: str) -> str:
    """`piece` with ASCII digits, and with blanks where it writes a number with its unit or a
    register number (the number check reads those)."""
    text = REGISTER_NUMBER.sub(lambda m: " " * len(m.group(0)), ascii_digits(piece))
    for mention in reversed(numbers_in(text)):
        if mention.unit is not None:
            text = (
                f"{text[: mention.start]}{' ' * (mention.end - mention.start)}{text[mention.end :]}"
            )
    return text


def without_unverified_phone_numbers(answer: str, evidence: Sequence[str]) -> str | None:
    """The answer without the sentences that give a phone number no tool returned and that is not
    a known line, plus a short note; None when what is left is too short to stand as an answer."""
    raw = [n for item in evidence for n in _DIGITS_ONLY.findall(ascii_digits(item))]
    known = set(raw) | KNOWN_LINES

    def invented(piece: str) -> bool:
        text = _without_quantities(piece)  # a strength, a price or a register number is no phone
        if not _CALLING.search(text):
            return False
        groups = (re.sub(r"\D", "", group) for group in _DIGIT_GROUP.findall(text))
        return any(len(digits) >= 3 and digits not in known for digits in groups)

    flagged = [piece for piece in _SENTENCE_ENDS.split(answer) if invented(piece)]
    return without_listed_sentences(answer, flagged) if flagged else answer


# A line left with only citation marks ("[2]") once the sentence they belonged to was removed.
_ONLY_CITATIONS = re.compile(r"\s*(?:[-*•]\s*)?(?:\[\d+\]\s*)+")


def _is_heading(line: str) -> bool:
    return line.strip().strip("*#_ ").endswith(":")


def _without_empty_headings(text: str) -> str:
    """Drops a heading line ("Uses:") with nothing under it before the next heading or the end:
    left behind when every sentence under it was removed."""
    lines = text.splitlines()
    kept: list[str] = []
    for index, line in enumerate(lines):
        if _is_heading(line):
            below = next((later for later in lines[index + 1 :] if later.strip()), None)
            if below is None or _is_heading(below):
                continue
        kept.append(line)
    return "\n".join(kept)


# Phrases that point back at an earlier turn ("your previous question", "as I mentioned"), in the
# search form (normalized): in a new conversation there is none, so such a sentence is invented.
_EARLIER_TURN = tuple(
    normalize_text(phrase)
    for phrase in (
        "سؤالك السابق",
        "سؤالك الاول",
        "سؤالك اللي فات",
        "اجابتي السابقة",
        "ردي السابق",
        "رسالتك السابقة",
        "كما ذكرت سابقا",
        "كما ذكرت لك",
        "كما ذكرنا",
        "مثل ما قلت لك",
        "زي ما قلتلك",
        "سبق وذكرت",
        "سبق ان ذكرت",
        "اكرر نصيحتي",
        "previous question",
        "earlier question",
        "my previous answer",
        "as i mentioned",
        "as mentioned earlier",
        "as i said before",
        "you asked earlier",
    )
)


def without_earlier_turn_references(answer: str) -> str:
    """The answer without the sentences that refer to an earlier question or answer: call it only
    when the conversation has none. If nearly nothing would be left, the answer is kept as it is
    (the other guardrails still apply)."""
    pieces = _SENTENCE_ENDS.split(answer)
    kept = [p for p in pieces if not any(phrase in normalize_text(p) for phrase in _EARLIER_TURN)]
    if len(kept) == len(pieces):
        return answer
    joined = "".join(
        piece if i == 0 or kept[i - 1].endswith("\n") else f" {piece}"
        for i, piece in enumerate(kept)
    )
    rest = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return rest if len(rest) >= _MIN_KEPT_CHARS else answer
