"""The last clause of a sentence, which a check may cut while the rest of the sentence stays.

Models join a fact from a source and one from memory in one sentence: "the scientific name is X,
and it is used to treat Y [1]." A check that removed whole sentences removed the right half with
the wrong one (evaluation report 2026-12-03, root cause B). A clause here is what follows the last
comma or semicolon (Arabic or Latin) up to the citations and end mark; cutting it leaves a whole
sentence with its citations. Nothing here knows any medicine.
"""

import re

_CLAUSE_START = re.compile(r"[,،;؛]\s*$")
_SEPARATOR = re.compile(r"[,،;؛]")
_CLAUSE_TAIL = re.compile(r"(?:\s*\[\d+\])*\s*[.!?؟]?\s*")
_MIN_CLAUSE = 4


def trailing_clause(sentence: str, part: str) -> tuple[int, int] | None:
    """Where `part` is the last clause of `sentence`, as (start, end); None when it is not."""
    part = part.strip().rstrip(".!?؟")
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
