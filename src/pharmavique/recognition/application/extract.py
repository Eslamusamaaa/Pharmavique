"""`VisionReader` in two stages: extract all the text, then identify the medicines in it.

Stage 1 (`TextReader`) only transcribes. Stage 2 (`MedicineIdentifier`, a language model) reads that
text and picks the medicines out of it. Its answer is checked here, whatever the medicine:

- a medicine whose source line is not in the extracted text is dropped (never added by the model);
- a name keeps every letter and number of the written line, and only spaces and marks may differ.
  The model was once allowed a name its registry search had returned, to correct a misread letter.
  The search always returns the closest names, however far, so on real shelves (2026-12-23) it
  turned "Musidin" into Fucidin and "Mirabet" into Betmiga, and corrected nothing. The registry's
  closest names are the line's candidates, for a person to confirm;
- a strength or a form that is not in the text is dropped, and so is a dose it took for one
  ("Nodosis 1BD" came back with the strength "1BD");
- a prescription line shows the name, strength and form only: never the written line, which can
  hold a dose (CLAUDE.md: no dosing).

A shelf skips stage 2: its reader answers with the names alone, one box per line.

When the identifier is missing or fails, each extracted line is searched by its name and strength
(without its list number and dose), and only lines whose best registry match is strong are kept, as
written, so the scan still answers without a language model.

A prescription and a shelf are read by two different readers at the same time (2026-12-23). One
alone wrote real medicines nobody had written ("Motilium" for a handwritten "Mobitil"), so a name is
sure only when both wrote it, with the same strength. A shelf lists the names of both. A
prescription takes its names from the first, the better one with handwriting: the second only
confirms them, or stands in when the first fails.
"""

import asyncio
from dataclasses import replace

from pharmavique.recognition.application.ports import (
    CandidateFinder,
    MedicineIdentifier,
    TextReader,
)
from pharmavique.recognition.domain.scans import (
    DEFAULT_MIN_SCORE,
    ExtractedLine,
    IdentifiedMedicine,
    ScanKind,
    appears_in,
    brand_letters,
    is_strength,
    name_part,
    one_list,
    split_strength,
    states_unit,
    text_lines,
    without_trademarks,
    written_in,
)
from pharmavique.shared_kernel.quantities import plain_amounts
from pharmavique.shared_kernel.text import normalize_text


class ExtractThenIdentify:
    def __init__(
        self,
        reader: TextReader,
        identifier: MedicineIdentifier | None,
        finder: CandidateFinder,
        *,
        pair: tuple[TextReader, TextReader] | None = None,
        min_score: float = DEFAULT_MIN_SCORE,
    ) -> None:
        """`reader` reads alone; `pair`, two different readers, reads what one alone misreads."""
        self._reader = reader
        self._pair = pair
        self._identifier = identifier
        self._finder = finder
        self._min_score = min_score

    async def read(self, image: bytes, media_type: str, kind: ScanKind) -> list[ExtractedLine]:
        if self._pair is None or kind is ScanKind.BOX:
            readings = [await self._reader.read_text(image, media_type, kind)]
        else:
            readings = await _read_by(self._pair, image, media_type, kind)
        readings = [plain_amounts(without_trademarks(reading)) for reading in readings]
        if kind is ScanKind.SHELF:
            lines = _listed(one_list(readings))
        else:
            text = next((reading for reading in readings if text_lines(reading)), "")
            lines = await self._medicines(text, kind)
        if len(readings) == 1:
            return lines
        # both must have written the name with every number the registry is searched with
        return [
            replace(
                line, read_once=not all(written_in(r, line.name, line.query()) for r in readings)
            )
            for line in lines
        ]

    async def _medicines(self, text: str, kind: ScanKind) -> list[ExtractedLine]:
        if not text_lines(text):
            return []
        if self._identifier is not None:
            try:
                found = await self._identifier.identify(text, kind)
            except Exception:  # any failure of the model: the plain search below still answers
                found = None
            if found is not None:
                lines = [line for m in found if (line := _checked(m, text, kind))]
                if lines:
                    return lines
                # nothing usable (no medicine named, or none on the image): the text was read, so
                # the plain search still looks (a photographed prescription came back empty)
        return await self._searched_lines(text, kind)

    async def _searched_lines(self, text: str, kind: ScanKind) -> list[ExtractedLine]:
        lines = []
        for line in text_lines(text):
            # the whole line with its number and dose matches a clear name only weakly (a printed
            # prescription was "nothing read" when the identifier was busy, QA 2026-12-02)
            written = name_part(line, kind)
            best = await self._finder.find(written, 1)
            if best and best[0].score >= self._min_score:
                lines.append(_line(line, *split_strength(written), None, kind))
        return lines


async def _read_by(
    pair: tuple[TextReader, TextReader], image: bytes, media_type: str, kind: ScanKind
) -> list[str]:
    """What each reader wrote. One that failed wrote nothing; when both failed, so has the scan."""
    answers = await asyncio.gather(
        *(reader.read_text(image, media_type, kind) for reader in pair), return_exceptions=True
    )
    failures = [answer for answer in answers if isinstance(answer, BaseException)]
    if len(failures) == len(answers):
        raise failures[0]
    return ["" if isinstance(answer, BaseException) else answer for answer in answers]


def _listed(text: str) -> list[ExtractedLine]:
    """The boxes of a shelf as its reader listed them: the name up to its strength, then what is
    printed after it (its form). A strength without a name ("312.5mg/5ml") is no box."""
    lines = []
    for line in text_lines(text):
        written = name_part(line, ScanKind.SHELF)
        if brand_letters(written):
            form = line.partition(written)[2].strip() or None
            lines.append(ExtractedLine(line, *split_strength(written), form))
    return lines


def _checked(medicine: IdentifiedMedicine, text: str, kind: ScanKind) -> ExtractedLine | None:
    """What the model answered, held to what is written (see the module docstring)."""
    source, name = plain_amounts(medicine.source_text), plain_amounts(medicine.name)
    if not name.strip() or not appears_in(source, text):
        return None  # not on the image: the model added it
    # up to the strength: never the dose after it
    written = name if written_in(source, name, None) else source
    name, strength = split_strength(name_part(written, kind))
    if strength is None and (strength := _kept_strength(medicine.strength, source, text, kind)):
        name = _without_end(name, strength)  # "Euthyrox 50" and "50"
    if form := _kept_form(medicine.form, text, kind):
        name = _without_end(name, form)
    return _line(source, name, strength, form, kind)


def _line(
    source: str, name: str, strength: str | None, form: str | None, kind: ScanKind
) -> ExtractedLine:
    line = ExtractedLine(source.strip(), name, strength, form)
    return replace(line, raw_text=line.query()) if kind is ScanKind.PRESCRIPTION else line


def _kept_strength(strength: str | None, source: str, text: str, kind: ScanKind) -> str | None:
    """A strength that was written, and is no dose. Without its unit it must stand on the line of
    the name on a prescription; on a box it often has a line of its own."""
    strength = plain_amounts(strength or "").strip()
    whole = states_unit(strength) or kind is not ScanKind.PRESCRIPTION
    lines = text_lines(text) if whole else [source]
    return strength if any(is_strength(strength, line) for line in lines) else None


def _kept_form(form: str | None, text: str, kind: ScanKind) -> str | None:
    """The form when one of its words is in the text, maybe shortened ("tab", "inh", "susp"),
    without any number the model left in it ("Tab 1x2")."""
    starts = {word[:3] for word in normalize_text(text).split() if len(word) > 2}
    words = name_part(form or "", kind).split()
    kept = " ".join(word for word in words if not any(char.isdigit() for char in word))
    return kept if any(word[:3] in starts for word in normalize_text(kept).split()) else None


def _without_end(name: str, part: str) -> str:
    """The name without a strength or form that is told apart from it."""
    words, count = name.split(), len(part.split())
    if len(words) > count and normalize_text(" ".join(words[-count:])) == normalize_text(part):
        return " ".join(words[:-count])
    return name
