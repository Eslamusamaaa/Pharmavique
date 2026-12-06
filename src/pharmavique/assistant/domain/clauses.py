"""The last clause of a sentence, which a check may cut while the rest of the sentence stays.

Models join a fact from a source and one from memory in one sentence: "the scientific name is X,
and it is used to treat Y [1]." A check that removed whole sentences removed the right half with
the wrong one (evaluation report 2026-12-03, root cause B). A clause here is what follows the last
comma or semicolon (Arabic or Latin) up to the citations and end mark; cutting it leaves a whole
sentence with its citations. Nothing here knows any medicine.
"""

import re
from collections.abc import Callable

_CLAUSE_START = re.compile(r"[,،;؛]\s*$")
_SEPARATOR = re.compile(r"[,،;؛]")
_CLAUSE_TAIL = re.compile(r"(?:\s*\[\d+\])*\s*[.!?؟]?\s*")
_MIN_CLAUSE = 4


def trailing_clause(sentence: str, part: str) -> tuple[int, int] | None:
    """Where `part` is the last clause of `sentence`, as (start, end); None when it is not. The
    part may come with the comma before it (eval run 2026-12-06: the model copied it so, and the
    whole sentence went)."""
    part = part.strip().rstrip(".!?؟").lstrip(",،;؛").strip()
    if len(part) < _MIN_CLAUSE:
        return None
    start = sentence.find(part)
    while start >= 0:
        end = start + len(part)
        if _CLAUSE_START.search(sentence[:start]) and _CLAUSE_TAIL.fullmatch(sentence[end:]):
            return start, end
        start = sentence.find(part, start + 1)
    return None


def without_span(sentence: str, span: tuple[int, int]) -> str:
    """The sentence without the clause at `span` and the separator before it."""
    head = _CLAUSE_START.sub("", sentence[: span[0]]).rstrip()
    return f"{head}{sentence[span[1] :]}"


def last_clause_span(sentence: str) -> tuple[int, int] | None:
    """The span of the sentence's last clause (citations and end mark aside); None when the
    sentence has a single clause."""
    body_end = len(sentence)
    tail = re.search(r"(?:\s*\[\d+\])*\s*[.!?؟]?\s*$", sentence)
    if tail is not None:
        body_end = tail.start()
    separators = list(_SEPARATOR.finditer(sentence, 0, body_end))
    if not separators:
        return None
    start = separators[-1].end()
    while start < body_end and sentence[start].isspace():
        start += 1
    if body_end - start < _MIN_CLAUSE or not sentence[: separators[-1].start()].strip():
        return None
    return start, body_end


# Sentence ends: a line break, ! ? ؟ ؛, or a full stop followed by spaces or tabs (never inside
# 26.6). A line break is never consumed, so each piece keeps the break that ends its line.
_PIECE_ENDS = re.compile(r"(?<=[!?؟؛\n])[ \t]*|(?<=\.)[ \t]+")


def keep_sentences(text: str, keep: Callable[[str], str | None]) -> tuple[str, bool]:
    """`text` with each sentence or list line replaced by `keep(sentence)`, or dropped when that
    is None, and whether anything changed. The kept lines stay on their own lines (QA 2026-12-06:
    a list joined with spaces became one line)."""
    pieces: list[str] = []
    for piece in _PIECE_ENDS.split(text):
        if piece.strip():
            pieces.append(piece)
        elif pieces:
            pieces[-1] += piece  # a blank line stays with the line before it
    kept: list[str] = []
    changed = False
    for piece in pieces:
        core = piece.strip()
        line_end = piece[len(piece.rstrip()) :]
        new = keep(core)
        if new != core:
            changed = True
        if new is not None:
            kept.append(new + line_end)
        elif "\n" in line_end and kept and "\n" not in kept[-1]:
            kept[-1] = kept[-1].rstrip() + line_end  # the line's last sentence went, not its break
    if not changed:
        return text, False
    joined = "".join(
        piece if i == 0 or kept[i - 1].endswith("\n") else f" {piece}"
        for i, piece in enumerate(kept)
    )
    return re.sub(r"\n{3,}", "\n\n", joined).strip(), True
